import unittest
from backend.tests.live_env import isolated_live_environment
from backend.mobster.native_live_chat_reports import LiveChatReports, cleanup_chat
from backend.mobster.native_live_control import LiveConflict
from backend.mobster.feed_repository import ModeratorAccessDenied

A="11111111-1111-4111-8111-111111111111"
R="22222222-2222-4222-8222-222222222222"
M="33333333-3333-4333-8333-333333333333"
B="44444444-4444-4444-8444-444444444444"
C="55555555-5555-4555-8555-555555555555"
class Conn:
    def __init__(self,rows):
        self.rows=iter(rows);self.calls=[];self.rowcount=4
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,args=None): self.calls.append((sql,args))
    def fetchone(self): return next(self.rows)
@isolated_live_environment
class LiveReportTests(unittest.TestCase):
    def test_report_dedup_and_budget(self):
        payload={"messageId":M,"reason":"spam"}
        conn=Conn([(A,),(B,),(B,),(1,)])
        self.assertTrue(LiveChatReports(conn).submit(A,R,payload)["accepted"])
        self.assertEqual(len(conn.calls),4)
        conn=Conn([(A,),(B,),(B,),None,(20,)])
        with self.assertRaises(LiveConflict): LiveChatReports(conn).submit(A,R,payload)
        conn=Conn([(A,),(B,),(B,),None,(0,)])
        self.assertTrue(LiveChatReports(conn).submit(A,R,payload)["accepted"])
        self.assertIn("ON CONFLICT",conn.calls[-1][0])
    def test_independent_review(self):
        payload={"reportId":R,"decision":"removed"}
        with self.assertRaises(ModeratorAccessDenied):
            LiveChatReports(Conn([(1,),(M,),(B,"approved"),(A,"pending")])).review(A,payload)
        conn=Conn([(1,),(M,),(B,"approved"),(A,"pending")])
        self.assertEqual(LiveChatReports(conn).review(C,payload)["state"],"removed")
        self.assertIn("native_live_chat_review",conn.calls[-3][0])
        self.assertIn("native_live_chat_report",conn.calls[-1][0])
    def test_cleanup_bounded(self):
        conn=Conn([(True,)])
        self.assertEqual(cleanup_chat(conn),{"deleted":4,"busy":False})
        self.assertEqual(conn.calls[-1][1],(30,200))
        self.assertIn("FOR UPDATE SKIP LOCKED",conn.calls[-1][0])
        self.assertIn("DELETE FROM native_live_chat_message",conn.calls[-1][0])
        conn=Conn([(False,)])
        self.assertTrue(cleanup_chat(conn)["busy"])
        self.assertEqual(len(conn.calls),1)
        with self.assertRaises(ValueError): cleanup_chat(conn,limit=501)
