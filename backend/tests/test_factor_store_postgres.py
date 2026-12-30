"""Real isolated PostgreSQL factor transactions; no production database or account."""
import base64
import concurrent.futures
import hashlib
import os
import secrets
import tempfile
import unittest
import uuid
from urllib.parse import parse_qs, urlsplit

from mobster.factor_crypto import FactorKeyring, _hotp
from mobster.factor_store import FactorStore
from mobster.migrations import apply_migrations
from backend.tests.native_postgres import NativePostgres, native_available

DSN = os.environ.get("MOBSTER_AUTH_TEST_DATABASE_URL")


@unittest.skipUnless(DSN or native_available(), "requires disposable PostgreSQL")
class FactorStorePostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        if DSN:
            opts = conninfo_to_dict(DSN)
            if not opts.get("host", "").startswith("/") or not opts.get("dbname", "").startswith("auth_"):
                raise RuntimeError("factor tests require a local isolated auth database")
            cls.dsn = DSN
        else:
            root = tempfile.TemporaryDirectory()
            cls.addClassCleanup(root.cleanup)
            server = NativePostgres(root.name)
            cls.addClassCleanup(server.cleanup)
            cls.dsn = server.get_uri()
        cls.schema = "factor_trial_" + uuid.uuid4().hex
        with psycopg.connect(cls.dsn) as db:
            db.execute("CREATE SCHEMA " + cls.schema)
        cls.addClassCleanup(cls.cleanup_schema)
        with cls.db() as db:
            applied = apply_migrations(db)
            assert 122 in applied
        with cls.db() as db:
            assert not apply_migrations(db)

    @classmethod
    def db(cls):
        import psycopg
        return psycopg.connect(cls.dsn, options="-c search_path=" + cls.schema + ",public")

    @classmethod
    def cleanup_schema(cls):
        import psycopg
        with psycopg.connect(cls.dsn) as db:
            db.execute("DROP SCHEMA " + cls.schema + " CASCADE")

    def setUp(self):
        self.account, self.other = uuid.uuid4(), uuid.uuid4()
        self.binding = hashlib.sha256(secrets.token_bytes(32)).digest()
        self.store = FactorStore(FactorKeyring({"test": secrets.token_bytes(32)}, "test"))
        with self.db() as db:
            for account in (self.account, self.other):
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",
                           (account, "factor_" + account.hex[:15]))

    def enroll(self, purpose="consumer"):
        with self.db() as db:
            result = self.store.begin_initial_enrollment(db, self.account, purpose, self.binding, "synthetic")
        encoded = parse_qs(urlsplit(result.setup_uri).query)["secret"][0]
        seed = base64.b32decode(encoded + "=" * ((-len(encoded)) % 8))
        with self.db() as db:
            step = db.execute("SELECT floor(extract(epoch FROM clock_timestamp())/30)::bigint").fetchone()[0]
            verified = self.store.verify(db,self.account,purpose,"enroll",self.binding,result.challenge,_hotp(seed,step))
        self.assertTrue(verified.accepted)
        self.assertEqual(len(verified.recovery_codes),10)
        return seed,step,verified.recovery_codes

    def test_autocommit_connection_is_rejected(self):
        with self.db() as db:
            db.autocommit=True
            with self.assertRaises(ValueError):
                self.store.begin_initial_enrollment(db,self.account,"consumer",self.binding,"synthetic")

    def test_enrollment_proof_binding_and_secret_storage(self):
        with self.db() as db:
            enrollment = self.store.begin_initial_enrollment(db,self.account,"consumer",self.binding,"synthetic")
            self.assertNotIn("otpauth", repr(enrollment))
            encoded=parse_qs(urlsplit(enrollment.setup_uri).query)["secret"][0]
            seed=base64.b32decode(encoded + "="*((-len(encoded))%8))
            step=db.execute("SELECT floor(extract(epoch FROM clock_timestamp())/30)::bigint").fetchone()[0]
            value=_hotp(seed,step)
            self.assertFalse(self.store.verify(db,self.other,"consumer","enroll",self.binding,enrollment.challenge,value).accepted)
            self.assertFalse(self.store.verify(db,self.account,"operator","enroll",self.binding,enrollment.challenge,value).accepted)
            self.assertFalse(self.store.verify(db,self.account,"consumer","enroll",b"x"*32,enrollment.challenge,value).accepted)
            db.execute("INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at) VALUES (%s,%s,%s,now()+interval '1 hour')",(uuid.uuid4(),self.account,secrets.token_bytes(32)))
            result=self.store.verify(db,self.account,"consumer","enroll",self.binding,enrollment.challenge,value)
            self.assertTrue(result.accepted)
            self.assertEqual(len(result.recovery_codes),10)
            self.assertNotIn(result.recovery_codes[0], repr(result))
            self.assertFalse(self.store.verify(db,self.account,"consumer","enroll",self.binding,enrollment.challenge,value).accepted)
            state, ciphertext=db.execute("SELECT state,seed_ciphertext FROM mobster_auth_factor WHERE account_id=%s",(self.account,)).fetchone()
            self.assertEqual(state,"active")
            self.assertNotIn(seed, bytes(ciphertext))
            self.assertEqual(db.execute("SELECT count(*) FROM fluxhub_auth_session WHERE account_id=%s AND revoked_at IS NULL",(self.account,)).fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_factor_recovery_code WHERE factor_id IN (SELECT factor_id FROM mobster_auth_factor WHERE account_id=%s)",(self.account,)).fetchone()[0],10)

    def test_login_step_replay_across_challenges_and_atomic_race(self):
        seed,last,_=self.enroll()
        with self.db() as db:
            token=self.store.begin_proof(db,self.account,"consumer","login",self.binding)
            self.assertFalse(self.store.verify(db,self.account,"consumer","login",self.binding,token,_hotp(seed,last)).accepted)
        fresh=_hotp(seed,last+1)
        def verify():
            with self.db() as db:
                return self.store.verify(db,self.account,"consumer","login",self.binding,token,fresh).accepted
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda _: verify(),range(2)))
        self.assertEqual(sorted(outcomes),[False,True])
        with self.db() as db:
            again=self.store.begin_proof(db,self.account,"consumer","step_up",self.binding)
            self.assertFalse(self.store.verify(db,self.account,"consumer","step_up",self.binding,again,fresh).accepted)
            self.assertEqual(db.execute("SELECT last_step FROM mobster_auth_factor WHERE account_id=%s",(self.account,)).fetchone()[0],last+1)

    def test_attempts_persist_across_reissued_challenges(self):
        with self.db() as db:
            e=self.store.begin_initial_enrollment(db,self.account,"consumer",self.binding,"synthetic")
        for _ in range(5):
            with self.db() as db:
                self.assertFalse(self.store.verify(db,self.account,"consumer","enroll",self.binding,e.challenge,"not-code").accepted)
        with self.db() as db:
            self.assertEqual(db.execute("SELECT attempts FROM mobster_factor_challenge WHERE account_id=%s",(self.account,)).fetchone()[0],5)
            e2=self.store.begin_initial_enrollment(db,self.account,"consumer",self.binding,"synthetic")
        for _ in range(5):
            with self.db() as db:
                self.assertFalse(self.store.verify(db,self.account,"consumer","enroll",self.binding,e2.challenge,"not-code").accepted)
        with self.db() as db:
            e3=self.store.begin_initial_enrollment(db,self.account,"consumer",self.binding,"synthetic")
            self.assertFalse(self.store.verify(db,self.account,"consumer","enroll",self.binding,e3.challenge,"not-code").accepted)
            self.assertEqual(db.execute("SELECT attempts FROM mobster_factor_attempt_budget WHERE account_id=%s",(self.account,)).fetchone()[0],10)
            self.assertEqual(db.execute("SELECT attempts FROM mobster_factor_challenge WHERE account_id=%s",(self.account,)).fetchone()[0],0)

    def test_recovery_one_use_and_distinct_operator_audience(self):
        _,_,codes=self.enroll()
        with self.db() as db:
            self.assertIsNone(self.store.begin_proof(db,self.account,"operator","recovery",self.binding))
            token=self.store.begin_proof(db,self.account,"consumer","recovery",self.binding)
            self.assertTrue(self.store.verify(db,self.account,"consumer","recovery",self.binding,token,codes[0]).accepted)
            token2=self.store.begin_proof(db,self.account,"consumer","recovery",self.binding)
            self.assertFalse(self.store.verify(db,self.account,"consumer","recovery",self.binding,token2,codes[0]).accepted)
            self.assertEqual(db.execute("""SELECT count(*) FROM mobster_factor_recovery_code
               WHERE consumed_at IS NOT NULL AND factor_id IN (SELECT factor_id FROM mobster_auth_factor WHERE account_id=%s)""",(self.account,)).fetchone()[0],1)
