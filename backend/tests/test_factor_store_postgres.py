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

    def test_password_login_requires_factor_before_session_and_refresh(self):
        import io,json
        from mobster.auth_service import PasswordAuthService, build_bearer_verifier, InvalidCredentials
        from mobster.factor_login import ConsumerFactorLogin
        from mobster.http_api import FeedHttpApi
        passwords=PasswordAuthService()
        username="factor_"+self.account.hex[:15]
        password="synthetic-test-password-long"
        with self.db() as db:
            db.execute("INSERT INTO mobster_password_credential(account_id,password_hash) VALUES (%s,%s)",
                       (self.account,passwords.password_hasher.hash(password)))
            old=passwords.create_username_session(db,username,password)
        seed,last,_=self.enroll()
        # Simulate a pre-enrollment stale credential even if revocation were
        # missed; the independent assurance predicate must still reject it.
        with self.db() as db:
            db.execute("UPDATE fluxhub_auth_session SET revoked_at=NULL WHERE account_id=%s",(self.account,))
            self.assertIsNone(passwords.authenticate_access_token(db,old["accessToken"]))
            with self.assertRaises(InvalidCredentials):
                passwords.rotate_refresh_token(db,old["refreshToken"])
        api=FeedHttpApi(self.db,b"x"*32,build_bearer_verifier(self.db,passwords),
                        auth_service=passwords,factor_login=ConsumerFactorLogin(self.store))
        def call(path,payload,expected,capable=False):
            status=[]
            body=json.dumps(payload).encode()
            headers={"HTTP_X_MOBSTER_AUTHENTICATOR":"1"} if capable else {}
            result=b"".join(api({"PATH_INFO":path,"REQUEST_METHOD":"POST",
              "CONTENT_LENGTH":str(len(body)),"CONTENT_TYPE":"application/json",
              "wsgi.input":io.BytesIO(body),**headers},lambda s,h:status.append((s,h))))
            self.assertEqual(int(status[0][0][:3]),expected)
            self.assertEqual(dict(status[0][1])["Cache-Control"],"no-store")
            return json.loads(result)
        primary={"username":username,"password":password}
        self.assertEqual(call("/auth/username-sessions",primary,409)["code"],"authenticator_required")
        pending=call("/auth/username-sessions",primary,202,True)
        self.assertTrue(pending["mfaRequired"])
        self.assertNotIn("accessToken",pending)
        self.assertNotIn("refreshToken",pending)
        proof={k:pending[k] for k in ("challenge","bindingToken")}
        self.assertEqual(call("/auth/totp/verify",{**proof,"code":"bad"},401)["code"],"invalid_factor")
        with self.db() as db:
            self.assertEqual(db.execute("SELECT attempts FROM mobster_factor_challenge WHERE challenge_sha256=%s",
                (hashlib.sha256(proof["challenge"].encode()).digest(),)).fetchone()[0],1)
        session=call("/auth/totp/verify",{**proof,"code":_hotp(seed,last+1)},200)
        self.assertIn("accessToken",session)
        self.assertIn("refreshToken",session)
        call("/auth/totp/verify",{**proof,"code":_hotp(seed,last+1)},401)
        with self.db() as db:
            self.assertEqual(passwords.authenticate_access_token(db,session["accessToken"]),str(self.account))
            refreshed=passwords.rotate_refresh_token(db,session["refreshToken"])
            self.assertEqual(passwords.authenticate_access_token(db,refreshed["accessToken"]),str(self.account))

    def test_invalidated_challenge_cannot_be_used_as_session_receipt(self):
        from mobster.auth_service import PasswordAuthService
        from mobster.factor_login import FactorRequired
        self.enroll()
        with self.db() as db:
            old=self.store.begin_proof(db,self.account,"consumer","login",self.binding)
            self.store.begin_proof(db,self.account,"consumer","login",self.binding)
            with db.cursor() as cur:
                with self.assertRaises(FactorRequired):
                    PasswordAuthService._issue_session(cur,self.account,
                        factor_receipt=(hashlib.sha256(old.encode()).digest(),self.binding))
            self.assertEqual(db.execute("SELECT count(*) FROM fluxhub_auth_session WHERE account_id=%s",
                                        (self.account,)).fetchone()[0],0)

    def test_passkey_primary_returns_only_pending_factor(self):
        from backend.tests.test_native_accounts_postgres import TestAuthenticator
        from mobster.passkey_service import PasskeyAuthService
        from mobster.factor_login import ConsumerFactorLogin, FactorRequired
        device=TestAuthenticator()
        service=PasskeyAuthService(rp_id=device.rp,rp_name="Mobster",expected_origins=["https://"+device.rp])
        with self.db() as db:
            options=service.begin_signup(db)
            result=service.complete_registration(db,None,None,options["challengeId"],device.response(options,True),purpose="signup")
        self.account=uuid.UUID(result["accountId"])
        seed,last,_=self.enroll()
        with self.db() as db:
            options=service.begin_authentication(db,None)
            with self.assertRaises(FactorRequired):
                service.complete_authentication(db,options["challengeId"],device.response(options,False))
        with self.db() as db:
            options=service.begin_authentication(db,None)
            coordinator=ConsumerFactorLogin(self.store)
            pending=service.complete_authentication(db,options["challengeId"],device.response(options,False),
                factor_login=coordinator,factor_capable=True)
            self.assertTrue(pending["mfaRequired"])
            self.assertNotIn("accessToken",pending)
        with self.db() as db:
            session=coordinator.complete(db,pending["challenge"],pending["bindingToken"],_hotp(seed,last+1))
            self.assertEqual(session["accountId"],str(self.account))
            self.assertIn("accessToken",session)

    def test_credential_change_invalidates_existing_primary_continuation(self):
        from mobster.auth_service import PasswordAuthService
        from mobster.factor_login import ConsumerFactorLogin
        seed,last,_=self.enroll()
        coordinator=ConsumerFactorLogin(self.store)
        with self.db() as db:
            pending=coordinator.begin(db,self.account)
            with db.cursor() as cur:
                PasswordAuthService.revoke_account_sessions(cur,self.account)
        with self.db() as db:
            self.assertIsNone(coordinator.complete(db,pending["challenge"],pending["bindingToken"],_hotp(seed,last+1)))

    def test_management_initial_enrollment_requires_release_gate_and_recent_native_proof(self):
        from unittest.mock import patch
        from mobster.auth_service import PasswordAuthService, InvalidCredentials
        from mobster.factor_management import ConsumerFactorManagement, EnrollmentUnavailable
        service=ConsumerFactorManagement(self.store,enrollment_ready=True)
        with self.db() as db:
            with db.cursor() as cur:
                row,session_id=PasswordAuthService._issue_session(cur,self.account)
            token=row["accessToken"]
            self.assertFalse(service.status(db,self.account,token)["enrollmentAvailable"])
            with self.assertRaises(InvalidCredentials):
                service.begin(db,self.account,token)
            db.execute("UPDATE fluxhub_auth_session SET step_up_at=now() WHERE session_id=%s",(session_id,))
            with self.assertRaises(EnrollmentUnavailable):
                service.begin(db,self.account,token)
            with patch("mobster.factor_management.activation_active",return_value=True):
                self.assertTrue(service.status(db,self.account,token)["enrollmentAvailable"])
                pending=service.begin(db,self.account,token)
                encoded=parse_qs(urlsplit(pending["setupUri"]).query)["secret"][0]
                seed=base64.b32decode(encoded+"="*((-len(encoded))%8))
                step=db.execute("SELECT floor(extract(epoch FROM clock_timestamp())/30)::bigint").fetchone()[0]
                result=service.confirm(db,self.account,token,pending["enrollmentId"],_hotp(seed,step))
                self.assertTrue(result["enabled"])
                self.assertTrue(result["signInRequired"])
                self.assertEqual(len(result["recoveryCodes"]),10)
                self.assertNotIn("accessToken",result)
                self.assertIsNone(PasswordAuthService.authenticate_access_token(db,token))

    def test_backup_recovery_is_reset_only_and_replaces_factor_once(self):
        from mobster.auth_service import PasswordAuthService
        from mobster.factor_login import ConsumerFactorLogin
        from mobster.factor_management import ConsumerFactorManagement
        old_seed,last,old_codes=self.enroll()
        coordinator=ConsumerFactorLogin(self.store)
        management=ConsumerFactorManagement(self.store,enrollment_ready=False)
        with self.db() as db:
            pending=coordinator.begin(db,self.account)
            recovery=management.begin_recovery(db,pending["challenge"],pending["bindingToken"])
            self.assertTrue(recovery["recoveryRequired"])
            self.assertIsNone(coordinator.complete(db,pending["challenge"],pending["bindingToken"],_hotp(old_seed,last+1)))
            ticket=management.prove_recovery(db,recovery["challenge"],recovery["bindingToken"],old_codes[0])
            self.assertTrue(ticket["resetRequired"])
            self.assertNotIn("accessToken",ticket)
            self.assertIsNone(PasswordAuthService.authenticate_access_token(db,ticket["resetTicket"]))
        with self.db() as db:
            setup=management.start_reset(db,ticket["resetTicket"])
            encoded=parse_qs(urlsplit(setup["setupUri"]).query)["secret"][0]
            new_seed=base64.b32decode(encoded+"="*((-len(encoded))%8))
            self.assertNotEqual(old_seed,new_seed)
            step=db.execute("SELECT floor(extract(epoch FROM clock_timestamp())/30)::bigint").fetchone()[0]
            result=management.finish_reset(db,ticket["resetTicket"],setup["enrollmentId"],_hotp(new_seed,step))
            self.assertTrue(result["signInRequired"])
            self.assertEqual(len(result["recoveryCodes"]),10)
            self.assertNotIn("accessToken",result)
            self.assertIsNone(management.start_reset(db,ticket["resetTicket"]))
            self.assertIsNone(management.finish_reset(db,ticket["resetTicket"],setup["enrollmentId"],_hotp(new_seed,step)))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_auth_factor WHERE account_id=%s",(self.account,)).fetchone()[0],1)
        with self.db() as db:
            pending=coordinator.begin(db,self.account)
            recovery=management.begin_recovery(db,pending["challenge"],pending["bindingToken"])
            self.assertIsNone(management.prove_recovery(db,recovery["challenge"],recovery["bindingToken"],old_codes[1]))

    def test_authorized_disable_purges_seed_and_revokes_session(self):
        from mobster.factor_management import ConsumerFactorManagement
        from mobster.factor_login import ConsumerFactorLogin
        from mobster.auth_service import PasswordAuthService
        seed,last,_=self.enroll()
        coordinator=ConsumerFactorLogin(self.store)
        management=ConsumerFactorManagement(self.store)
        with self.db() as db:
            pending=coordinator.begin(db,self.account)
            session=coordinator.complete(db,pending["challenge"],pending["bindingToken"],_hotp(seed,last+1))
            token=session["accessToken"]
            db.execute("UPDATE fluxhub_auth_session SET step_up_at=now() WHERE account_id=%s",(self.account,))
            result=management.disable(db,self.account,token)
            self.assertFalse(result["enabled"])
            self.assertTrue(result["signInRequired"])
            self.assertIsNone(PasswordAuthService.authenticate_access_token(db,token))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_auth_factor WHERE account_id=%s",(self.account,)).fetchone()[0],0)
