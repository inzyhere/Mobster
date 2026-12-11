import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.comment_service import change_comment, list_comments, review_comment
from backend.mobster.feed_repository import ModeratorAccessDenied

OWNER = "11111111-1111-4111-8111-111111111111"
AUTHOR = "22222222-2222-4222-8222-222222222222"
POST = "33333333-3333-4333-8333-333333333333"
COMMENT = "44444444-4444-4444-8444-444444444444"

class CommentTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_create_is_pending_and_owner_scoped(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), ("pending",)]
        result = change_comment(self.conn, OWNER, {"action":"create","postId":POST,
            "commentId":COMMENT,"body":" Hello "})
        self.assertEqual(result["state"], "pending")
        self.assertEqual(self.cur.execute.call_args_list[1].args[1], (COMMENT,POST,OWNER,"Hello"))

    def test_read_hides_other_pending_comments(self):
        self.cur.fetchone.return_value = (AUTHOR,)
        self.cur.fetchall.return_value = []
        list_comments(self.conn, OWNER, POST)
        sql, args = self.cur.execute.call_args.args
        self.assertIn("c.state = 'pending' AND c.author_id = %s", sql)
        self.assertEqual(args, [POST,OWNER,OWNER,OWNER,21])

    def test_delete_only_own_comment(self):
        change_comment(self.conn, OWNER, {"action":"remove","commentId":COMMENT})
        self.assertEqual(self.cur.execute.call_args.args[1], (OWNER,COMMENT))

    def test_review_requires_moderator(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ModeratorAccessDenied):
            review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})

    def test_no_self_review(self):
        self.cur.fetchone.side_effect = [(1,), (POST,OWNER,"pending")]
        with self.assertRaises(ModeratorAccessDenied):
            review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})

    @patch("backend.mobster.comment_service.emit_post_comment")
    def test_approval_notifies_only_after_review(self, emit):
        self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending"), (OWNER,)]
        result = review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})
        self.assertEqual(result["state"], "approved")
        emit.assert_called_once_with(self.conn, OWNER, AUTHOR, POST)
        self.conn.commit.assert_not_called()
