"""Isolated relay control: no real provider, network or user data."""
import os
import unittest
import uuid
from unittest.mock import MagicMock,Mock,patch
from backend.mobster.ephemeral_maintenance_relay import EphemeralMaintenanceRelay,PATH,claim,finish

FLAGS={"MOBSTER_EPHEMERAL_CLEANUP_ENABLED":"true","MOBSTER_EPHEMERAL_MAINTENANCE_RELAY_ENABLED":"true",
       "MOBSTER_EPHEMERAL_MAINTENANCE_TOKEN_HEX":"a"*64}

class MaintenanceUnit(unittest.TestCase):
    def setUp(self):
        self.connect=MagicMock()
        self.relay=EphemeralMaintenanceRelay(self.connect,env=FLAGS.copy())

    def call(self,path,*,auth="",method="POST",expected=200,**kwargs):
        status=[]
        def app(env,start):
            start(kwargs.get("app_status","200 OK"),[])
            return [b"body"]
        value=b"".join(self.relay.wrap(app)(dict(PATH_INFO=path,REQUEST_METHOD=method,HTTP_AUTHORIZATION=auth,**kwargs),
            lambda s,h,*_:status.append(s)))
        self.assertEqual(int(status[0][:3]),expected)
        return value

    def test_exact_operator_route_auth_and_no_payload(self):
        self.relay.wake=Mock(return_value=True)
        self.call(PATH,expected=401)
        self.call(PATH,auth="Bearer "+"b"*64,expected=401)
        self.call(PATH,auth="Bearer "+"a"*64,method="GET",expected=405)
        self.call(PATH,auth="Bearer "+"a"*64,CONTENT_LENGTH="1",expected=400)
        self.relay.wake.assert_not_called()
        self.call(PATH,auth="Bearer "+"a"*64,expected=202)
        self.relay.wake.assert_called_once()
        self.relay.env["MOBSTER_EPHEMERAL_MAINTENANCE_RELAY_ENABLED"]="false"
        self.call(PATH,auth="Bearer "+"a"*64,expected=404)

    def test_only_completed_trusted_request_wakes(self):
        self.relay.wake=Mock()
        self.call("/health")
        self.call("/v1/feed",auth="Bearer foo")
        self.call("/v1/me/social-capabilities",auth="Bearer bad",app_status="401 Unauthorized",expected=401)
        self.relay.wake.assert_not_called()
        self.call("/v1/me/social-capabilities",auth="Bearer valid",method="GET")
        self.relay.wake.assert_called_once()
        self.call("/v1/live/control/slot",HTTP_X_MOBSTER_LIVE_EDGE_TOKEN="verified")
        self.assertEqual(self.relay.wake.call_count,2)

    def test_aborted_iterable_does_not_wake(self):
        self.relay.wake=Mock()
        def app(env,start):
            start("200 OK",[])
            return iter([b"one",b"two"])
        result=self.relay.wrap(app)({"PATH_INFO":"/v1/me/social-capabilities","HTTP_AUTHORIZATION":"Bearer x"},Mock())
        self.assertEqual(next(result),b"one")
        result.close()
        self.relay.wake.assert_not_called()

    @patch("backend.mobster.ephemeral_maintenance_relay.reconcile",return_value=True)
    @patch("backend.mobster.ephemeral_maintenance_relay.cleanup_ephemeral")
    @patch("backend.mobster.ephemeral_maintenance_relay.finish")
    @patch("backend.mobster.ephemeral_maintenance_relay.claim",return_value="lease")
    def test_durable_lease_and_bounded_provider_cleanup(self,reserve,done,live,cleanup):
        self.relay._drain()
        reserve.assert_called_once()
        live.assert_called_once()
        cleanup.assert_called_once()
        self.assertEqual(cleanup.call_args.kwargs["batch_limit"],2)
        self.assertEqual(done.call_args.args[1:],("lease",True))
        reserve.return_value=None
        live.reset_mock();cleanup.reset_mock();done.reset_mock()
        self.relay._drain()
        live.assert_not_called();cleanup.assert_not_called();done.assert_not_called()

DSN=os.getenv("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")
@unittest.skipUnless(DSN,"requires isolated disposable PostgreSQL")
class MaintenancePostgres(unittest.TestCase):
    def test_separate_processes_cannot_claim_same_lease_and_retry_recovers(self):
        import psycopg
        from backend.tests.live_activation_fixture import validate_dsn
        from backend.mobster.migrations import apply_migrations
        validate_dsn(DSN)
        schema="ephemeral_maintenance_"+uuid.uuid4().hex
        with psycopg.connect(DSN) as con:con.execute("CREATE SCHEMA "+schema)
        try:
            def connect():return psycopg.connect(DSN,options="-c search_path="+schema+",public")
            with connect() as db:apply_migrations(db)
            with connect() as db:one=claim(db)
            self.assertIsNotNone(one)
            with connect() as db:self.assertIsNone(claim(db))
            with connect() as db:
                finish(db,one,True)
                self.assertTrue(db.execute("SELECT last_success FROM mobster_ephemeral_maintenance").fetchone()[0])
                self.assertIsNone(claim(db))
                db.execute("UPDATE mobster_ephemeral_maintenance SET next_attempt_at=now()-interval '1 second'")
            with connect() as db:two=claim(db)
            self.assertNotEqual(one,two)
            with connect() as db:
                finish(db,one,False)
                self.assertEqual(str(db.execute("SELECT lease_id FROM mobster_ephemeral_maintenance").fetchone()[0]),two)
        finally:
            with psycopg.connect(DSN) as db:db.execute("DROP SCHEMA "+schema+" CASCADE")
