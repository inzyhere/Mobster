import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone
from backend.mobster.native_live_chat import LiveChat, clean_body
from backend.mobster.native_live_control import LiveConflict, LiveNotFound
from backend.mobster.feed_repository import ModeratorAccessDenied

OWNER="11111111-1111-4111-8111-111111111111"
ROOM="22222222-2222-4222-8222-222222222222"
MID="33333333-3333-4333-8333-333333333333"
NOW=datetime(2026,12,11,tzinfo=timezone.utc)
class Connection:
    def __init__(self,rows=(),many=()):
        self.rows=iter(rows); self.many=many; self.calls=[]
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,args): self.calls.append((sql,args))
    def fetchone(self): return next(self.rows)
    def fetchall(self): return self.many
@isolated_live_environment
class ChatTests(unittest.TestCase):
    def test_plain_text(self):
        self.assertEqual(clean_body(" hello "),"hello")
        for bad in ("","x"*301,"x\0","x\u202e"):
            with self.assertRaises(ValueError): clean_body(bad)
    def test_pending_and_idempotent(self):
        conn=Connection([(OWNER,),(OWNER,),None,(0,),(0,),(MID,)])
        result=LiveChat(conn).send(OWNER,ROOM,{"messageId":MID,"body":"hello"})
        self.assertEqual(result["state"],"pending")
        self.assertIn("ON CONFLICT DO NOTHING",conn.calls[-1][0])
        conn=Connection([(OWNER,),(OWNER,),(ROOM,OWNER,"hello","pending")])
        self.assertEqual(LiveChat(conn).send(OWNER,ROOM,{"messageId":MID,"body":"hello"})["state"],"pending")
        self.assertEqual(len(conn.calls),3)
    def test_spam_limit(self):
        conn=Connection([(OWNER,),(OWNER,),None,(5,)])
        with self.assertRaises(LiveConflict): LiveChat(conn).send(OWNER,ROOM,{"messageId":MID,"body":"hello"})
    def test_snapshot_rechecks_eligibility_and_blocks(self):
        conn=Connection([(OWNER,)],[(MID,OWNER,"name","hello","pending",NOW)])
        self.assertEqual(LiveChat(conn).snapshot(OWNER,ROOM)["items"][0]["state"],"pending")
        self.assertIn("m.author_id=%s",conn.calls[-1][0])
        self.assertIn("account_block",conn.calls[-1][0])
        with self.assertRaises(LiveNotFound): LiveChat(Connection([None])).snapshot(OWNER,ROOM)
    def test_no_self_approval(self):
        conn=Connection([(1,),(ROOM,),(OWNER,"pending")])
        with self.assertRaises(ModeratorAccessDenied):
            LiveChat(conn).review(OWNER,ROOM,{"messageId":MID,"decision":"approved"})
