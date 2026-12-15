import unittest
from unittest.mock import MagicMock
from backend.mobster.notification_service import unread_count, _VISIBLE_INBOX

OWNER="10000000-0000-4000-8000-000000000001"

class UnreadNotificationTests(unittest.TestCase):
    def test_summary_uses_same_authorization_and_bounded_count(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(100,)
        self.assertEqual(unread_count(db,OWNER),{"unreadCount":100})
        sql,params=cur.execute.call_args.args
        self.assertIn(_VISIBLE_INBOX,sql)
        self.assertIn("n.read_at IS NULL LIMIT 100",sql)
        self.assertEqual(params,(OWNER,))
        db.commit.assert_not_called()

    def test_invalid_account_never_reads(self):
        db=MagicMock()
        with self.assertRaises(ValueError):
            unread_count(db,"invalid")
        db.cursor.assert_not_called()
