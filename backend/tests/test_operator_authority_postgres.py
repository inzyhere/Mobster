"""Operator schema checks on a disposable local auth database, never production."""
import os
import secrets
import tempfile
import unittest
import uuid

from backend.tests.native_postgres import NativePostgres, native_available
from mobster.migrations import apply_migrations

DSN=os.environ.get('MOBSTER_AUTH_TEST_DATABASE_URL')


@unittest.skipUnless(DSN or native_available(), 'requires disposable PostgreSQL')
class OperatorAuthorityPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        if DSN:
            opts=conninfo_to_dict(DSN)
            if not opts.get('host','').startswith('/') or not opts.get('dbname','').startswith('auth_'):
                raise RuntimeError('operator tests require local isolated auth database')
            cls.dsn=DSN
        else:
            root=tempfile.TemporaryDirectory()
            cls.addClassCleanup(root.cleanup)
            server=NativePostgres(root.name)
            cls.addClassCleanup(server.cleanup)
            cls.dsn=server.get_uri()
        cls.schema='operator_trial_'+uuid.uuid4().hex
        with psycopg.connect(cls.dsn) as db:
            db.execute('CREATE SCHEMA '+cls.schema)
        cls.addClassCleanup(cls.cleanup_schema)
        with cls.db() as db:
            assert 125 in apply_migrations(db)
        with cls.db() as db:
            assert not apply_migrations(db)

    @classmethod
    def db(cls):
        import psycopg
        return psycopg.connect(cls.dsn,options='-c search_path='+cls.schema+',public')

    @classmethod
    def cleanup_schema(cls):
        import psycopg
        with psycopg.connect(cls.dsn) as db:
            db.execute('DROP SCHEMA '+cls.schema+' CASCADE')

    def test_no_default_owner_and_no_public_authority(self):
        with self.db() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_operator_authority').fetchone()[0],0)
            self.assertEqual(db.execute("""SELECT count(*) FROM pg_class c CROSS JOIN LATERAL
              aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) a
              WHERE c.oid='mobster_operator_authority'::regclass AND a.grantee=0""").fetchone()[0],0)

    def test_singleton_and_expiry_constraints(self):
        import psycopg
        account,other,device,session=(uuid.uuid4() for _ in range(4))
        # Rollback synthetic provisioning even when the assertions pass.
        with self.db() as db:
            for aid in (account,other):
                db.execute('INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)',
                           (aid,'operator_'+aid.hex[:15]))
            sql="""INSERT INTO mobster_operator_authority(account_id,generation,rp_id,origin,
                credential_id,credential_public_key,device_id,device_public_key,change_ref)
                VALUES (%s,1,'admin.example.invalid','https://admin.example.invalid',%s,%s,%s,%s,'synthetic')"""
            db.execute(sql,(account,secrets.token_bytes(32),secrets.token_bytes(64),device,secrets.token_bytes(91)))
            self.assertFalse(db.execute('SELECT enabled FROM mobster_operator_authority').fetchone()[0])
            with self.assertRaises(psycopg.errors.UniqueViolation), db.transaction():
                db.execute(sql,(other,secrets.token_bytes(32),secrets.token_bytes(64),uuid.uuid4(),secrets.token_bytes(91)))
            session_sql="""INSERT INTO mobster_operator_session(session_id,account_id,generation,device_id,
                   access_sha256,refresh_sha256,absolute_expires_at,access_expires_at)
                   VALUES (%s,%s,1,%s,%s,%s,statement_timestamp()+interval '8 hours',statement_timestamp()+interval '5 minutes')"""
            with self.assertRaises(psycopg.errors.ForeignKeyViolation), db.transaction():
                db.execute(session_sql,(session,other,device,secrets.token_bytes(32),secrets.token_bytes(32)))
            db.execute(session_sql,(session,account,device,secrets.token_bytes(32),secrets.token_bytes(32)))
            with self.assertRaises(psycopg.errors.CheckViolation), db.transaction():
                db.execute("UPDATE mobster_operator_session SET absolute_expires_at=created_at+interval '9 hours'")
            with self.assertRaises(psycopg.errors.CheckViolation), db.transaction():
                db.execute("""INSERT INTO mobster_operator_proof_challenge(challenge_sha256,account_id,generation,
                 device_id,kind,context_sha256,expires_at) VALUES (%s,%s,1,%s,'refresh',%s,statement_timestamp()+interval '1 minute')""",
                           (secrets.token_bytes(32),account,device,secrets.token_bytes(32)))
            db.rollback()
