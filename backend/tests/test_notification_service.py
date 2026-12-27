import unittest
from unittest.mock import MagicMock
from datetime import datetime, timezone
from backend.mobster.notification_service import inbox, change_notification, emit_new_follower, notification_detail

OWNER = "11111111-1111-4111-8111-111111111111"
ACTOR = "22222222-2222-4222-8222-222222222222"
NOTICE = "33333333-3333-4333-8333-333333333333"

class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_inbox_scoped_and_block_filtered(self):
        self.cur.fetchall.return_value = []
        self.assertEqual(inbox(self.conn, OWNER)["items"], [])
        sql, params = self.cur.execute.call_args.args
        self.assertIn("n.recipient_id = %s", sql)
        self.assertIn("account_block", sql)
        self.assertEqual(params, [OWNER, 21])

    def test_mark_and_dismiss_are_owner_scoped(self):
        for action in ("read", "unread", "dismiss"):
            change_notification(self.conn, OWNER, {"id": NOTICE, "action": action})
            sql, params = self.cur.execute.call_args.args
            self.assertIn("recipient_id = %s AND notification_id = %s", sql)
            self.assertEqual(params, (OWNER, NOTICE))

    def test_no_arbitrary_creation_or_recipient_override(self):
        for payload in ({"id": NOTICE, "action": "create"},
                        {"id": NOTICE, "action": "read", "recipientId": ACTOR}):
            with self.assertRaises(ValueError):
                change_notification(self.conn, OWNER, payload)
        self.conn.cursor.assert_not_called()

    def test_trusted_producer_deduplicates(self):
        emit_new_follower(self.conn, OWNER, ACTOR)
        sql, params = self.cur.execute.call_args.args
        self.assertIn("ON CONFLICT DO NOTHING", sql)
        self.assertEqual(params[1:], (OWNER, ACTOR))

    def test_no_self_notification(self):
        with self.assertRaises(ValueError):
            emit_new_follower(self.conn, OWNER, OWNER)
        self.conn.cursor.assert_not_called()

    def test_cursor_and_read_state(self):
        row = (NOTICE, ACTOR, "", "m_temp", "new_follower", datetime.now(timezone.utc), None, None, None, None, None, False, None, None)
        self.cur.fetchall.return_value = [row, row]
        result = inbox(self.conn, OWNER, limit=1)
        self.assertFalse(result["items"][0]["read"])
        self.assertEqual(result["items"][0]["actorName"], "Mobster member")
        inbox(self.conn, OWNER, limit=1, cursor=result["nextCursor"])
        self.assertIn("(n.created_at, n.notification_id) < (%s, %s)", self.cur.execute.call_args.args[0])

    def test_redundant_read_state_changes_are_filtered_in_sql(self):
        for action, predicate in (("read", " AND read_at IS NULL"),
                                  ("unread", " AND read_at IS NOT NULL"),
                                  ("dismiss", " AND dismissed_at IS NULL")):
            with self.subTest(action=action):
                self.assertEqual(change_notification(self.conn, OWNER, {"id": NOTICE, "action": action}),
                                 {"accepted": True})
                sql, params = self.cur.execute.call_args.args
                self.assertTrue(sql.endswith(predicate))
                self.assertEqual(params, (OWNER, NOTICE))

    def test_detail_is_owner_scoped_and_enriched(self):
        self.cur.fetchall.return_value = [(NOTICE, ACTOR, "Creator", "creator", "comment_like",
            datetime.now(timezone.utc), None, NOTICE, ACTOR, None, OWNER, True, "Track title", "Comment text")]
        result = notification_detail(self.conn, OWNER, NOTICE)["item"]
        self.assertEqual(result["actorUsername"], "creator")
        self.assertEqual(result["avatarAssetId"], OWNER)
        self.assertEqual(result["commentId"], ACTOR)
        self.assertEqual(result["postId"], NOTICE)
        self.assertTrue(result["externalDiscussion"])
        self.assertEqual(result["contentTitle"], "Track title")
        self.assertEqual(result["commentPreview"], "Comment text")
        sql, params = self.cur.execute.call_args.args
        self.assertIn("n.recipient_id = %s", sql)
        self.assertIn("n.notification_id = %s", sql)
        self.assertIn("mobster_profile_avatar", sql)
        self.assertEqual(params, [OWNER, NOTICE, 1])
        self.cur.fetchall.return_value = []
        self.assertEqual(notification_detail(self.conn, OWNER, NOTICE), {"item": None})
