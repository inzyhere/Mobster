import asyncio
import hashlib
import json
import unittest
from unittest.mock import patch, MagicMock, AsyncMock
from backend.mobster.realtime_gateway import Gateway, credentials, parse_frame, authorized_replay

OWNER="10000000-0000-4000-8000-000000000001"
TOKEN=b"a"*40
DIGEST=hashlib.sha256(TOKEN).digest()
SCOPE={"path":"/v1/realtime","headers":[(b"authorization",b"Bearer "+TOKEN)],"query_string":b""}

def frame(kind,cursor):
    return {"type":"websocket.receive","text":json.dumps({"type":kind,"cursor":cursor})}

class ProtocolTests(unittest.TestCase):
    def test_credentials_are_header_only_and_origin_checked(self):
        self.assertEqual(credentials(SCOPE,()),DIGEST)
        for scope in (dict(SCOPE,query_string=b"token=secret"),
                      dict(SCOPE,headers=SCOPE["headers"]*2),
                      dict(SCOPE,headers=SCOPE["headers"]+[(b"origin",b"https://evil.example")])):
            with self.assertRaises(PermissionError):
                credentials(scope,())
        allowed=dict(SCOPE,headers=SCOPE["headers"]+[(b"origin",b"https://app.example")])
        self.assertEqual(credentials(allowed,{"https://app.example"}),DIGEST)

    def test_resume_and_ack_strict(self):
        self.assertIsNone(parse_frame(frame("resume",None),"resume"))
        self.assertEqual(parse_frame(frame("ack","123"),"ack"),"123")
        for message in (frame("ack",None),frame("resume","3"),frame("ack",3),
                        {"type":"websocket.receive","bytes":b"123"},
                        {"type":"websocket.receive","text":'{"type":"ack","cursor":"1","cursor":"2"}'}):
            with self.assertRaises(ValueError):
                parse_frame(message,"ack")

    def test_revocation_and_account_scope(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=None
        with self.assertRaises(PermissionError):
            authorized_replay(lambda:db,DIGEST,None,None)
        db.close.assert_called()
        cur.fetchone.return_value=(OWNER,)
        with self.assertRaises(PermissionError):
            authorized_replay(lambda:db,DIGEST,"10000000-0000-4000-8000-000000000002",None)

class GatewayTests(unittest.IsolatedAsyncioTestCase):
    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    async def test_ordered_delivery_requires_ack(self):
        gateway=Gateway(None,None)
        gateway.executor=object()
        gateway.listening=True
        reset={"version":1,"cursor":"4","reset":True,"topics":["notifications"],"events":[],"hasMore":False}
        events={"version":1,"cursor":"5","reset":False,"topics":[],"events":[{"sequence":"5","topic":"library"}],"hasMore":False}
        gateway.read=AsyncMock(side_effect=[(OWNER,reset),(OWNER,events)])
        messages=asyncio.Queue()
        for message in ({"type":"websocket.connect"},frame("resume","4"),frame("ack","4")):
            messages.put_nowait(message)
        sent=[]
        async def send(message):
            sent.append(message)
        await asyncio.wait_for(gateway.socket(SCOPE,messages.get,send),2)
        self.assertEqual(sent[0]["type"],"websocket.accept")
        self.assertEqual(json.loads(sent[1]["text"])["cursor"],"5")
        self.assertEqual(sent[-1]["code"],4400)
        self.assertEqual(gateway.connections,0)
        self.assertFalse(gateway.subscribers)

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    async def test_wakeup_only_reaches_target(self):
        gateway=Gateway(None,None)
        a,b=asyncio.Event(),asyncio.Event()
        gateway.subscribers[OWNER].add(a)
        gateway.subscribers["other"].add(b)
        gateway.wake(OWNER)
        self.assertTrue(a.is_set())
        self.assertFalse(b.is_set())
        gateway.wake()
        self.assertTrue(b.is_set())

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"false"})
    async def test_disabled_gateway_rejects(self):
        gateway=Gateway(None,None)
        sent=[]
        async def receive():
            return {"type":"websocket.connect"}
        async def send(message):
            sent.append(message)
        await gateway.socket(SCOPE,receive,send)
        self.assertEqual(sent,[{"type":"websocket.close","code":1013}])
