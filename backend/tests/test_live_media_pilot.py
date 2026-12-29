import unittest
from unittest.mock import patch
from backend.mobster.live_media_pilot import config, sample, progressing, Observer, origin

ROOM = "11111111-1111-4111-8111-111111111111"


def path(count=2048, source="publisher-1"):
    return {"name":ROOM, "online":True, "available":True,
            "source":{"type":"rtmpConn","id":source},
            "tracks2":[{"codec":"H264"},{"codec":"MPEG-4 Audio"}], "inboundBytes":count}


class LiveMediaPilotTests(unittest.TestCase):
    def test_requires_progress_same_publisher(self):
        first = sample(ROOM,path(),10)
        self.assertTrue(progressing(first,sample(ROOM,path(4096),20)))
        self.assertFalse(progressing(first,sample(ROOM,path(),20)))
        self.assertFalse(progressing(first,sample(ROOM,path(4096,"new"),20)))
        self.assertFalse(progressing(first,sample(ROOM,path(4096),50)))
        self.assertIsNone(sample(ROOM,dict(path(),online=False),20))
        self.assertIsNone(sample(ROOM,dict(path(),tracks2=[{"codec":"MPEG-4 Audio"}]),20))

    def test_no_wildcard_access_or_public_protocols(self):
        cfg = config(ROOM,"a"*32,"b"*32,"c"*32)
        self.assertEqual(set(cfg["paths"]),{ROOM})
        self.assertFalse(cfg["paths"][ROOM]["overridePublisher"])
        self.assertFalse(cfg["webrtc"])
        self.assertFalse(cfg["paths"][ROOM]["record"])
        self.assertEqual(cfg["hlsDirectory"], "")
        self.assertNotIn("any",[u["user"] for u in cfg["authInternalUsers"]])
        with self.assertRaises(ValueError): origin("http://example.org")
        with self.assertRaises(ValueError): origin("https://user@example.org")

    def test_stall_never_sends_heartbeat(self):
        calls = []
        def request(url, headers, payload=None):
            calls.append((url,payload))
            if payload:
                return 200, {"roomId":ROOM,"roomState":"broadcasting"}
            return 200, path(2048 if len(calls)==1 else 4096)
        worker = Observer(ROOM,"https://example.org","a"*32,"b"*32,request)
        with patch("backend.mobster.live_media_pilot.time.monotonic",side_effect=[10,20,30]):
            self.assertEqual(worker.tick(),"waiting_for_media")
            self.assertEqual(worker.tick(),"accepted")
            self.assertEqual(worker.tick(),"waiting_for_media")
        self.assertEqual([p["action"] for _,p in calls if p],["start"])
