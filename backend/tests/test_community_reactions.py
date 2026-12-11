import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.community_reactions import set_post_like

OWNER = "11111111-1111-4111-8111-111111111111"
AUTHOR = "22222222-2222-4222-8222-222222222222"
POST = "33333333-3333-4333-8333-333333333333"


class CommunityReactionsTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    @patch("backend.mobster.community_reactions.emit_post_like")
    def test_like_reuses_feedback_and_notifies(self, emit):
        self.cur.fetchone.side_effect = [(AUTHOR,), (True,), (4,)]
        result = set_post_like(self.conn, OWNER, {"postId": POST, "liked": True})
        self.assertEqual(result, {"postId": POST, "liked": True, "likeCount": 4})
        self.assertIn("INSERT INTO feed_item_feedback", self.cur.execute.call_args_list[1].args[0])
        emit.assert_called_once_with(self.conn, AUTHOR, OWNER, POST)
        self.conn.commit.assert_not_called()

    @patch("backend.mobster.community_reactions.emit_post_like")
    def test_duplicate_like_does_not_notify(self, emit):
        self.cur.fetchone.side_effect = [(AUTHOR,), None, (4,)]
        set_post_like(self.conn, OWNER, {"postId": POST, "liked": True})
        emit.assert_not_called()

    @patch("backend.mobster.community_reactions.emit_post_like")
    def test_unlike_and_self_like_do_not_notify(self, emit):
        self.cur.fetchone.side_effect = [(AUTHOR,), (False,), (3,), (OWNER,), (True,), (1,)]
        set_post_like(self.conn, OWNER, {"postId": POST, "liked": False})
        set_post_like(self.conn, OWNER, {"postId": POST, "liked": True})
        emit.assert_not_called()

    def test_ineligible_post_rejected(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ValueError):
            set_post_like(self.conn, OWNER, {"postId": POST, "liked": True})
        sql = self.cur.execute.call_args.args[0]
        self.assertIn("ci.moderation_state = 'approved'", sql)
        self.assertIn("account_block", sql)
        self.assertEqual(self.cur.execute.call_count, 1)

    def test_bad_payload_rejected_without_query(self):
        for payload in ({"postId": POST, "liked": "true"},
                        {"postId": POST, "liked": True, "accountId": AUTHOR}):
            with self.assertRaises(ValueError):
                set_post_like(self.conn, OWNER, payload)
        self.conn.cursor.assert_not_called()
