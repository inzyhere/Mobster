import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import Mock
from backend.mobster.live_websocket_edge import ByteBudget, Rehearsal, LiveWebsocketEdge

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
