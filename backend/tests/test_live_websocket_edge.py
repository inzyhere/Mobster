import unittest
import subprocess
import sys
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock
from backend.mobster.live_websocket_edge import ByteBudget, Rehearsal, LiveWebsocketEdge, cleanup_tick, stop_media

ROOM="11111111-1111-4111-8111-111111111111"
PUBLISH="p"*43
VIEW="v"*43
NOW=datetime(2026,12,26,tzinfo=timezone.utc)


class LimitsTests(unittest.TestCase):
    def test_byte_budget_never_overruns(self):
        b=ByteBudget(10)
        self.assertTrue(b.reserve(4))
        self.assertFalse(b.reserve(7))
        self.assertFalse(b.reserve(-1))
        self.assertTrue(b.reserve(6))
        self.assertFalse(b.reserve(1))

    def test_rehearsal_exact_role_and_absolute_expiry(self):
        r=Rehearsal(ROOM,PUBLISH,VIEW,NOW+timedelta(minutes=3),clock=lambda:NOW)
        status,data=r.authorize("",{},{"purpose":"publish","grant":PUBLISH})
        self.assertEqual(status,200)
        self.assertEqual(data["expiresAt"],(NOW+timedelta(minutes=3)).isoformat())
        self.assertEqual(r.authorize("",{},{"purpose":"view","grant":PUBLISH})[0],403)
        self.assertEqual(r.authorize("",{},{"purpose":"publish","grant":"x"*43})[0],403)
        r.clock=lambda:NOW+timedelta(minutes=3)
        self.assertEqual(r.authorize("",{},{"purpose":"view","grant":VIEW})[0],403)


class CleanupTests(unittest.TestCase):
    def test_process_exits_before_ack_and_retries_are_idempotent(self):
        app=LiveWebsocketEdge(ROOM,Mock(),Mock(),lambda:True)
        app.live_transport=True
        process=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"])
        self.addCleanup(stop_media,process)
        calls=[]
        def request(url,hdr,payload):
            calls.append(payload)
            self.assertEqual(hdr,{"X-Mobster-Live-Edge-Token":"e"*43})
            self.assertTrue(url.endswith("/"+ROOM+"/cleanup"))
            if not payload:
                return 200,{"roomId":ROOM,"cleanupRequired":True}
            self.assertTrue(app.terminal)
            self.assertFalse(app.live_transport)
            self.assertIsNotNone(process.poll())
            return (503,{}) if len(calls)==2 else (200,{"roomId":ROOM,"acknowledged":True})
        self.assertFalse(cleanup_tick(app,process,"https://example.test","e"*43,request))
        self.assertTrue(cleanup_tick(app,process,"https://example.test","e"*43,request))
        self.assertEqual(calls,[{},{"acknowledge":True},{},{"acknowledge":True}])

    def test_wrong_room_or_unconfirmed_cleanup_never_stops_process(self):
        app=LiveWebsocketEdge(ROOM,Mock(),Mock(),lambda:True)
        process=Mock()
        for result in ({"roomId":"other","cleanupRequired":True},
                       {"roomId":ROOM,"cleanupRequired":False}):
            self.assertFalse(cleanup_tick(app,process,"https://example.test","e"*43,
                                          lambda *args:(200,result)))
        self.assertFalse(app.terminal)
        process.terminate.assert_not_called()

class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.guard=Mock()
        self.hls=Mock()
        def respond(env,start):
            start("200 OK",[("Content-Type","video/mp4")])
            return [b"example"]
        self.hls.side_effect=respond
        self.edge=LiveWebsocketEdge(ROOM,self.guard,self.hls,lambda:True,rehearsal=True)
        self.messages=[]
        async def send(msg):self.messages.append(msg)
        self.send=send

    async def get(self,path,auth=None,query=b""):
        self.messages.clear()
        await self.edge.http({"method":"GET","path":path,"query_string":query,
            "headers":[] if auth is None else [(b"authorization",auth.encode())]},self.send)
        return self.messages[0]["status"]

    async def test_no_archive_or_public_unprotected_media(self):
        path=f"/hls/{ROOM}/index.m3u8"
        self.assertEqual(await self.get(path),401)
        self.assertEqual(await self.get(path,"Bearer "+VIEW),403)
        self.hls.assert_not_called()
        self.edge.live_transport=True
        self.assertEqual(await self.get(path,"Bearer "+VIEW),200)
        self.assertEqual(self.edge.egress.remaining,64*1024*1024-7)
        self.edge.live_transport=False
        self.assertEqual(await self.get(path,"Bearer "+VIEW),403)
        self.assertEqual(self.hls.call_count,1)
        self.edge.terminal=True
        self.edge.live_transport=True
        self.assertEqual(await self.get(path,"Bearer "+VIEW),403)
        self.assertEqual(self.hls.call_count,1)
        self.assertEqual(await self.get(path,"Bearer "+VIEW,b"x=1"),400)

    async def test_wrong_room_or_replay_publisher_denied_without_auth(self):
        async def receive():return {"type":"websocket.connect"}
        self.edge.rehearsal_used=True
        await self.edge.ingest({"path":f"/ingest/{ROOM}","query_string":b"",
                               "headers":[(b"authorization",("Bearer "+PUBLISH).encode())]},
                               receive,self.send)
        self.assertEqual(self.messages,[{"type":"websocket.close","code":1008}])
        self.guard.verify.assert_not_called()
        self.messages.clear()
        self.edge.rehearsal_used=False
        await self.edge.ingest({"path":"/ingest/wrong","query_string":b"","headers":[]},receive,self.send)
        self.assertEqual(self.messages,[{"type":"websocket.close","code":1008}])


if __name__=="__main__":unittest.main()
