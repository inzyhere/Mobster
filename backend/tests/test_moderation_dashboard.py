import unittest
from unittest.mock import MagicMock
from backend.mobster.moderation_dashboard import review_access, safety_queue
from backend.mobster.feed_repository import ModeratorAccessDenied

OWNER = "11111111-1111-4111-8111-111111111111"

class ModerationDashboardTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_no_role(self):
        self.cur.fetchone.return_value = None
        self.assertEqual(review_access(self.conn, OWNER), {"content":False,"rights":False})

    def test_rights_only_role(self):
        self.cur.fetchone.return_value = (False,True)
        self.assertEqual(review_access(self.conn, OWNER), {"content":False,"rights":True})

    def test_safety_requires_content_permission(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ModeratorAccessDenied):
            safety_queue(self.conn, OWNER)

    def test_safety_status_read_only(self):
        self.cur.fetchone.return_value = (1,)
        self.cur.fetchall.return_value = []
        self.assertEqual(safety_queue(self.conn,OWNER), {"items":[]})
        sql = self.cur.execute.call_args.args[0]
        self.assertIn("safety_state IN",sql)
        self.assertNotIn("UPDATE",sql)
        self.conn.commit.assert_not_called()
