import unittest
from datetime import datetime, timezone, timedelta
from backend.mobster.live_publisher_guard import PublisherGuard, GuardedObserver, guarded_config

ROOM = "11111111-1111-4111-8111-111111111111"
CONN = "22222222-2222-4222-8222-222222222222"
NOW = datetime(2026,12,11,tzinfo=timezone.utc)
GRANT = "a"*43

class GuardTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.allow = True
        self.expiry = NOW+timedelta(seconds=60)
        def req(url,headers,payload=None):
            self.calls.append((url,payload))
            if url.endswith("/authorize/publish"):
                return (200 if self.allow else 401), {"allowed":self.allow,"roomId":ROOM,"purpose":"publish","expiresAt":self.expiry.isoformat()}
            if "/paths/get/" in url:
                return 200,{"name":ROOM,"source":{"type":"rtmpConn","id":CONN},"online":True,"available":True}
            if "/kick/" in url:
                return 200,{}
            raise AssertionError("unexpected request")
        self.guard = PublisherGuard(ROOM,"https://example.org","e"*43,"p"*43,"o"*43,"c"*43,req,lambda:NOW)
        self.payload = {"action":"publish","path":ROOM,"protocol":"rtmp","id":CONN,"user":"publisher","password":GRANT}

    def test_admission_deadline_and_revoke(self):
        self.assertEqual(self.guard.admit(self.payload),{"expireAt":self.expiry.isoformat()})
        self.assertTrue(self.guard.allowed(CONN))
        self.assertTrue(all(url.endswith("/authorize/publish") for url,_ in self.calls))
        self.allow=False
        self.assertFalse(self.guard.allowed(CONN))
        self.assertNotIn(CONN,self.guard.leases)
        self.assertIsNone(self.guard.admit(self.payload))

    def test_wrong_path_protocol_or_id_denied(self):
        for change in ({"path":"other"},{"protocol":"hls"},{"id":"invalid"},{"user":"preview"}):
            self.assertIsNone(self.guard.admit(dict(self.payload,**change)))
        self.assertFalse(self.calls)

    def test_watchdog_kicks_unknown_or_revoked_source(self):
        worker=GuardedObserver(self.guard,"i"*43)
        self.assertEqual(worker.tick(),"publisher_disconnected")
        self.assertEqual(self.calls[-1][0].split("/")[-1],CONN)
        self.guard.admit(self.payload)
        self.allow=False
        self.assertEqual(worker.tick(),"publisher_disconnected")
        self.assertTrue(all(not url.endswith("/events") for url,_ in self.calls))

    def test_config_has_no_static_publisher_or_anonymous_auth(self):
        cfg=guarded_config(ROOM,"p"*43,"o"*43,"c"*43)
        self.assertEqual(cfg["authMethod"],"http")
        self.assertNotIn("authInternalUsers",cfg)
        self.assertEqual(cfg["authHTTPExclude"],[])
        self.assertEqual(cfg["rtmpAddress"],"127.0.0.1:1935")
        self.assertFalse(cfg["paths"][ROOM]["overridePublisher"])

    def test_private_preview_and_admin_separated(self):
        self.assertEqual(self.guard.admit({"action":"api","user":"observer","password":"o"*43}),{})
        self.assertEqual(self.guard.admit({"action":"read","protocol":"hls","path":ROOM,"user":"preview","password":"p"*43}),{})
        self.assertIsNone(self.guard.admit({"action":"api","user":"preview","password":"p"*43}))
        self.assertFalse(self.calls)
