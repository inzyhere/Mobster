import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone, timedelta
from backend.mobster.native_live_control import LiveRoomControl

OWNER="11111111-1111-4111-8111-111111111111"
ROOM="22222222-2222-4222-8222-222222222222"
CONTENT="33333333-3333-4333-8333-333333333333"
NOW=datetime(2026,12,11,tzinfo=timezone.utc)

class Connection:
    def __init__(self, active=True):
        self.active=active
        self.calls=[]
        self.rows=iter([[(ROOM,CONTENT,NOW,NOW+timedelta(hours=1),"scheduled",None,None,0,None,None,"Room","catalogue_asset")],
                        [(CONTENT,"Video")]*101])
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,args): self.calls.append((sql,args))
    def fetchone(self): return (OWNER,) if self.active else None
    def fetchall(self): return next(self.rows)

@isolated_live_environment
class LiveDashboardTests(unittest.TestCase):
    def test_owner_only_and_bounded(self):
        conn=Connection()
        result=LiveRoomControl(conn).dashboard(OWNER)
        self.assertEqual(result["rooms"][0]["title"],"Room")
        self.assertEqual(len(result["eligibleVideos"]),100)
        self.assertTrue(result["videosTruncated"])
        self.assertFalse(result["roomsTruncated"])
        self.assertNotIn("grant",result["rooms"][0])
        for sql,args in conn.calls:
            self.assertEqual(args,(OWNER,))
            self.assertEqual(sql.count("%s"),len(args))
        self.assertIn("c.creator_account_id=%s",conn.calls[1][0])
        self.assertIn("rights_state = 'cleared'",conn.calls[2][0])
    def test_inactive_denied(self):
        conn=Connection(False)
        with self.assertRaises(PermissionError):
            LiveRoomControl(conn).dashboard(OWNER)
        self.assertEqual(len(conn.calls),1)
