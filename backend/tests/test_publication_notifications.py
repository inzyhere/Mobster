import unittest
from unittest.mock import MagicMock
from backend.mobster.publication_notifications import drain_publication_notices,BATCH_SIZE
from backend.mobster.notification_service import _VISIBLE_INBOX

class PublicationNoticeTests(unittest.TestCase):
    def test_bounded_atomic_page(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[("post","stamp",None),("actor",)]
        cur.fetchall.return_value=[(str(i),) for i in range(BATCH_SIZE)]
        self.assertEqual(drain_publication_notices(lambda:db),1)
        self.assertEqual(cur.execute.call_args.args[1],(str(BATCH_SIZE-1),"post"))
        sqls=[c.args[0] for c in cur.execute.call_args_list]
        self.assertTrue(any("f.created_at<=%s" in s for s in sqls))
        self.assertTrue(any("mobster_publication_notice_visible" in s and "ON CONFLICT DO NOTHING" in s for s in sqls))
        db.commit.assert_called_once()

    def test_ineligible_publication_completes_without_fanout(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[("post","stamp",None),None]
        self.assertEqual(drain_publication_notices(lambda:db),1)
        cur.fetchall.assert_not_called()
        self.assertIn("completed_at",cur.execute.call_args.args[0])

    def test_inbox_uses_current_visibility(self):
        self.assertIn("mobster_publication_notice_visible(n.post_id,n.recipient_id,n.actor_id)",_VISIBLE_INBOX)
