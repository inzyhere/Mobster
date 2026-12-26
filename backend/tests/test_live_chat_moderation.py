import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone
from unittest.mock import patch
from backend.mobster.native_live_chat import LiveChat
from backend.mobster.feed_repository import ModeratorAccessDenied

OWNER="11111111-1111-4111-8111-111111111111"
ROOM="22222222-2222-4222-8222-222222222222"
MID="33333333-3333-4333-8333-333333333333"
AUTHOR="44444444-4444-4444-8444-444444444444"
NOW=datetime(2026,12,11,tzinfo=timezone.utc)

class Conn:
    def __init__(self, rows=(), many=()):
        self.rows=iter(rows); self.many=many; self.calls=[]
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,args): self.calls.append((sql,args))
    def fetchone(self): return next(self.rows)
    def fetchall(self): return self.many

@isolated_live_environment
class GlobalChatReviewTests(unittest.TestCase):
    def test_queue_permission_and_priority(self):
        conn=Conn([(1,)],[(MID,ROOM,AUTHOR,"author","body",NOW,"room",False)])
        result=LiveChat(conn).global_queue(OWNER,limit=25)
        self.assertEqual(result["items"][0]["roomId"],ROOM)
        self.assertFalse(result["items"][0]["canApprove"])
        sql,args=conn.calls[-1]
        self.assertEqual(args,(OWNER,25))
        self.assertIn("m.author_id<>%s",sql)
        self.assertIn("ORDER BY can_approve DESC",sql)
        self.assertIn("account_block",sql)
        self.assertIn("rights_state = 'cleared'",sql)
        self.assertIn("interval '90 seconds'",sql)
        with self.assertRaises(ModeratorAccessDenied): LiveChat(Conn([None])).global_queue(OWNER)

    def test_review_delegates_room_and_role_checks(self):
        chat=LiveChat(Conn([(1,),(ROOM,)]))
        payload={"messageId":MID,"decision":"approved"}
        with patch.object(chat,"review",return_value={"messageId":MID,"state":"approved"}) as review:
            self.assertEqual(chat.review_global(OWNER,payload)["state"],"approved")
            review.assert_called_once_with(OWNER,ROOM,payload)
        with self.assertRaises(ModeratorAccessDenied):
            LiveChat(Conn([None])).review_global(OWNER,payload)
    def test_limits(self):
        for limit in (0,51,True):
            with self.assertRaises(ValueError): LiveChat(Conn()).global_queue(OWNER,limit=limit)
