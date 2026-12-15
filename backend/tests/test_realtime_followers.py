import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.realtime_followers import drain_followers, BATCH_SIZE
from backend.mobster.notification_service import _VISIBLE_INBOX

CONTENT="10000000-0000-4000-8000-000000000001"
OWNER="10000000-0000-4000-8000-000000000002"

class FollowerRelayTests(unittest.TestCase):
    def db(self, job, owner, followers):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[(True,), (True,), job, owner]
        cur.fetchall.return_value=followers
        return db,cur

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_page_advances_atomically(self):
        followers=[(f"20000000-0000-4000-8000-{i:012d}",) for i in range(BATCH_SIZE)]
        db,cur=self.db((CONTENT,None),(OWNER,),followers)
        self.assertEqual(drain_followers(lambda:db),1)
        self.assertEqual(cur.execute.call_args.args[1],(followers[-1][0],CONTENT))
        sqls=[c.args[0] for c in cur.execute.call_args_list]
        self.assertTrue(any("account_block" in sql for sql in sqls))
        self.assertTrue(any("INSERT INTO mobster_realtime_pending" in sql for sql in sqls))
        self.assertFalse(any("INSERT INTO mobster_notification" in sql for sql in sqls))
        db.commit.assert_called_once()

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_ineligible_content_does_not_fan_out(self):
        db,cur=self.db((CONTENT,None),None,[])
        self.assertEqual(drain_followers(lambda:db),1)
        self.assertTrue(cur.execute.call_args.args[0].startswith("DELETE FROM mobster_realtime_follower_pending"))
        cur.fetchall.assert_not_called()
        db.commit.assert_called_once()

    @patch.dict("os.environ",{"MOBSTER_REALTIME_ENABLED":"true"})
    def test_relay_failure_does_not_advance(self):
        db,cur=self.db((CONTENT,None),(OWNER,),[(OWNER,)])
        def execute(sql,*args):
            if "INSERT INTO mobster_realtime_pending" in sql:
                raise RuntimeError("unavailable")
        cur.execute.side_effect=execute
        with self.assertRaises(RuntimeError):
            drain_followers(lambda:db)
        db.commit.assert_not_called()
        db.rollback.assert_called_once()

    def test_reply_inbox_rechecks_parent(self):
        self.assertIn("n.kind = 'comment_reply'",_VISIBLE_INBOX)
        self.assertIn("p.author_id=n.recipient_id",_VISIBLE_INBOX)
        self.assertIn("p.state='approved'",_VISIBLE_INBOX)
