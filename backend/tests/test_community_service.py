import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock
from backend.mobster.community_service import list_text_posts

OWNER = "11111111-1111-4111-8111-111111111111"
POST = "22222222-2222-4222-8222-222222222222"

class CommunityServiceTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cur = self.connection.cursor.return_value.__enter__.return_value
        self.cur.fetchall.return_value = []

    def test_public_requires_visibility_moderation_and_block_filter(self):
        list_text_posts(self.connection, OWNER)
        sql, args = self.cur.execute.call_args.args
        self.assertIn("ci.moderation_state = 'approved'", sql)
        self.assertIn("sp.visibility = 'public'", sql)
        self.assertIn("ci.safety_state IN ('clean','unscanned')", sql)
        self.assertIn("account_block", sql)
        self.assertEqual(args, [OWNER, OWNER, OWNER, OWNER, OWNER, OWNER, 21])

    def test_own_pending_posts_are_owner_scoped(self):
        self.cur.fetchall.return_value = [(POST, OWNER, "member", "Member", "Hello",
            datetime.now(timezone.utc), "public", "pending", "published", False, False, 0, "text", None, False)]
        result = list_text_posts(self.connection, OWNER, own=True)
        self.assertEqual(result["items"][0]["moderationState"], "pending")
        sql, args = self.cur.execute.call_args.args
        self.assertIn("sp.creator_account_id = %s", sql)
        self.assertEqual(args, [OWNER, OWNER, OWNER, OWNER, OWNER, 21])

    def test_invalid_cursor_rejected(self):
        with self.assertRaises(ValueError):
            list_text_posts(self.connection, OWNER, cursor="bad")
        self.cur.execute.assert_not_called()

    def test_pagination(self):
        row = (POST, OWNER, "member", "Member", "Hello", datetime.now(timezone.utc),
               "public", "approved", "published", True, True, 2, "text", None, False)
        self.cur.fetchall.return_value = [row, row]
        page = list_text_posts(self.connection, OWNER, limit=1)
        self.assertEqual(len(page["items"]), 1)
        list_text_posts(self.connection, OWNER, limit=1, cursor=page["nextCursor"])
        self.assertIn("(sp.created_at, sp.post_id) < (%s, %s)", self.cur.execute.call_args.args[0])

    def test_own_media_submissions_include_attachment(self):
        self.cur.fetchall.return_value = [(POST, OWNER, "member", "Member", "",
            datetime.now(timezone.utc), "public", "pending", "published",
            False, False, 0, "video", POST, True)]
        result = list_text_posts(self.connection, OWNER, own=True)["items"][0]
        self.assertEqual(result["postType"], "video")
        self.assertTrue(result["isShort"])
        self.assertEqual(result["attachmentContentId"], POST)
        self.assertNotIn("sp.post_type = 'text'", self.cur.execute.call_args.args[0])
