import unittest
from backend.mobster.live_publisher_guard import guarded_config, PublisherGuard, GuardedObserver
from datetime import datetime,timezone

ROOM="11111111-1111-4111-8111-111111111111"
CONN="22222222-2222-4222-8222-222222222222"

class RtmpsPilotTests(unittest.TestCase):
    def test_tls_configuration_is_strict_and_local(self):
        cfg=guarded_config(ROOM,"p"*43,"o"*43,"c"*43,tls=True)
        self.assertEqual(cfg["rtmpEncryption"],"strict")
        self.assertEqual(cfg["rtmpsAddress"],"127.0.0.1:1936")
        self.assertEqual(cfg["rtmpServerKey"],"/live-tls/server.key")
        self.assertEqual(cfg["rtmpServerCert"],"/live-tls/server.crt")
        self.assertEqual(guarded_config(ROOM,"p"*43,"o"*43,"c"*43)["rtmpEncryption"],"no")

    def test_unknown_tls_publisher_kicked_on_tls_endpoint(self):
        calls=[]
        def request(url,headers,payload=None):
            calls.append(url)
            if "/paths/get/" in url:
                return 200,{"source":{"type":"rtmpsConn","id":CONN}}
            return 200,{}
        guard=PublisherGuard(ROOM,"https://example.org","e"*43,"p"*43,"o"*43,"c"*43,request)
        self.assertEqual(GuardedObserver(guard,"i"*43).tick(),"publisher_disconnected")
        self.assertEqual(calls[-1],"http://127.0.0.1:9997/v3/rtmps/conns/kick/"+CONN)
