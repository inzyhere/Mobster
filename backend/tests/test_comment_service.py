import unittest
import os
from unittest.mock import MagicMock, patch
from backend.mobster.comment_service import change_comment, list_comments, review_comment, _annotate_attachments
from backend.mobster.feed_repository import ModeratorAccessDenied

OWNER = "11111111-1111-4111-8111-111111111111"
AUTHOR = "22222222-2222-4222-8222-222222222222"
POST = "33333333-3333-4333-8333-333333333333"
COMMENT = "44444444-4444-4444-8444-444444444444"
ROOT = "55555555-5555-4555-8555-555555555555"
CHILD = "66666666-6666-4666-8666-666666666666"

class CommentTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_text_create_is_immediately_approved_and_owner_scoped(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), None, ("approved",)]
        result = change_comment(self.conn, OWNER, {"action":"create","postId":POST,
            "commentId":COMMENT,"body":" Hello "})
        self.assertEqual(result["state"], "approved")
        calls = self.cur.execute.call_args_list
        collision = next(call for call in calls if "SELECT 1 FROM mobster_comment_media" in call.args[0])
        insert = next(call for call in calls if "INSERT INTO mobster_post_comment" in call.args[0])
        readback = next(call for call in calls if "SELECT state FROM mobster_post_comment" in call.args[0])
        self.assertEqual(collision.args[1], (COMMENT,))
        self.assertEqual(insert.args[1], (COMMENT, POST, OWNER, "Hello", None, None, None, None, None, None, "approved"))
        self.assertEqual(readback.args[1], (COMMENT, OWNER, POST, "Hello", None, None, None, None, None, None))
        self.assertLess(calls.index(collision), calls.index(insert))
        self.assertIn("ON CONFLICT DO NOTHING", insert.args[0])

    def test_text_retry_preserves_original_pending_or_removed_state(self):
        request = {"action":"create","postId":POST,"commentId":COMMENT,"body":"hello"}
        for state in ("pending", "removed", "approved"):
            self.cur.reset_mock(side_effect=True)
            self.cur.fetchone.side_effect = [(AUTHOR,), None, (state,)]
            self.assertEqual(change_comment(self.conn, OWNER, request)["state"],state)
            self.assertFalse(any("UPDATE mobster_post_comment" in call.args[0]
                for call in self.cur.execute.call_args_list))

    def test_reply_to_approved_comment_uses_existing_parent(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), None, (ROOT,), ("approved",)]
        result = change_comment(self.conn, OWNER, {"action": "create", "postId": POST,
            "commentId": COMMENT, "body": "Thanks", "parentId": ROOT})
        self.assertEqual(result["state"], "approved")
        calls = self.cur.execute.call_args_list
        insert = next(call for call in calls if "INSERT INTO mobster_post_comment" in call.args[0])
        self.assertEqual(insert.args[1][:5], (COMMENT, POST, OWNER, "Thanks", ROOT))
        self.assertTrue(any("c.parent_id IS NULL" in call.args[0] and "c.state='approved'" in call.args[0]
                            for call in calls))

    def test_reply_to_visible_child_remains_in_root_thread(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), None, (ROOT,), (CHILD,), ("approved",)]
        result = change_comment(self.conn, OWNER, {"action": "create", "postId": POST,
            "commentId": COMMENT, "body": "@other Thanks", "parentId": ROOT, "replyToId": CHILD})
        self.assertEqual(result["state"], "approved")
        calls = self.cur.execute.call_args_list
        target = next(call for call in calls if "c.parent_id=%s" in call.args[0])
        insert = next(call for call in calls if "INSERT INTO mobster_post_comment" in call.args[0])
        self.assertEqual(target.args[1], (CHILD, POST, ROOT, OWNER, OWNER))
        self.assertEqual(insert.args[1][:5], (COMMENT, POST, OWNER, "@other Thanks", ROOT))
        self.assertLess(calls.index(target), calls.index(insert))

    def test_child_target_gate_rejects_unavailable_before_insert(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), None, (ROOT,), None]
        with self.assertRaisesRegex(ValueError, "reply target unavailable"):
            change_comment(self.conn, OWNER, {"action": "create", "postId": POST,
                "commentId": COMMENT, "body": "Reply", "parentId": ROOT, "replyToId": CHILD})
        calls = self.cur.execute.call_args_list
        target = next(call for call in calls if "c.parent_id=%s" in call.args[0])
        self.assertIn("c.post_id=%s", target.args[0])
        self.assertIn("c.state='approved'", target.args[0])
        self.assertIn("a.account_status='active'", target.args[0])
        self.assertIn("b.blocker_account_id=%s AND b.blocked_account_id=c.author_id", target.args[0])
        self.assertIn("b.blocked_account_id=%s AND b.blocker_account_id=c.author_id", target.args[0])
        self.assertFalse(any("INSERT INTO mobster_post_comment" in call.args[0] for call in calls))

    def test_reply_target_cannot_exist_without_root(self):
        with self.assertRaisesRegex(ValueError, "reply target requires a parent"):
            change_comment(self.conn, OWNER, {"action": "create", "postId": POST,
                "commentId": COMMENT, "body": "Reply", "replyToId": CHILD})
        self.cur.execute.assert_not_called()

    @patch.dict(os.environ, {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1", "MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY":"prod-test-fixture"}, clear=True)
    @patch("backend.mobster.comment_service.lookup")
    def test_direct_gif_attaches_pending_and_retry_never_queries_provider(self, lookup):
        gif = {"provider": "klipy", "id": "clap"}
        request = {"action":"create", "postId":POST, "commentId":COMMENT, "body":"", "gif":gif}
        self.cur.fetchone.side_effect = [(AUTHOR,), None, None, ("pending",)]
        self.assertEqual(change_comment(self.conn, OWNER, request)["state"], "pending")
        lookup.assert_not_called()
        insert = next(call for call in self.cur.execute.call_args_list if "INSERT INTO mobster_post_comment" in call.args[0])
        self.assertEqual(insert.args[1], (COMMENT, POST, OWNER, "", None, None, None, "klipy", "clap", None, "pending"))
        self.cur.reset_mock(side_effect=True)
        self.cur.fetchone.side_effect = [(AUTHOR,), None, ("pending",)]
        self.assertEqual(change_comment(self.conn, OWNER, request)["state"], "pending")
        lookup.assert_not_called()
        self.assertFalse(any("INSERT INTO mobster_post_comment" in call.args[0]
            for call in self.cur.execute.call_args_list))

    @patch.dict(os.environ, {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1", "MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY":"prod-test-fixture"}, clear=True)
    def test_moderator_must_attest_to_exact_saved_delivery(self):
        delivery = {"url":"https://static.klipy.com/a.gif?track=keep",
                    "previewUrl":"https://static.klipy.com/a.webp", "title":"Clap", "attribution":""}
        for claimed in ({"provider":"klipy","id":"clap"},
                        {"provider":"klipy","id":"clap","delivery":dict(delivery, url="https://static.klipy.com/b.gif")}):
            self.cur.reset_mock(side_effect=True)
            self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending",None,None,None,"klipy","clap",delivery),
                                            (OWNER,), (1,)]
            with self.assertRaisesRegex(ValueError, "independent client inspection"):
                review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved","reviewedGif":claimed})
            self.assertFalse(any("INSERT INTO mobster_comment_review" in call.args[0] for call in self.cur.execute.call_args_list))

    @patch.dict(os.environ, {"MOBSTER_KLIPY_DEV_ACCOUNT_ID": OWNER, "MOBSTER_KLIPY_DEV_CLIENT_APP_KEY":"dev-test-fixture"}, clear=True)
    @patch("backend.mobster.comment_service.lookup")
    def test_direct_gif_delivery_preserves_original_urls_and_validates_before_insert(self, lookup):
        import json
        delivery = {"url": "https://static.klipy.com/a.gif?tracking=exact%2Bvalue",
                    "previewUrl": "https://static1.klipy.com/a.webp",
                    "title": "Clap", "attribution": "Creator"}
        gif = {"provider": "klipy", "id": "clap", "delivery": delivery}
        request = {"action":"create", "postId":POST, "commentId":COMMENT, "body":"", "gif":gif}
        self.cur.fetchone.side_effect = [(AUTHOR,), None, None, ("pending",)]
        self.assertEqual(change_comment(self.conn, OWNER, request)["state"], "pending")
        insert = next(call for call in self.cur.execute.call_args_list if "INSERT INTO mobster_post_comment" in call.args[0])
        self.assertEqual(json.loads(insert.args[1][-2]), delivery)
        self.cur.reset_mock(side_effect=True)
        gif["delivery"] = dict(delivery, url="https://static.klipy.com.evil.test/a.gif")
        with self.assertRaisesRegex(ValueError, "invalid GIF delivery URL"):
            change_comment(self.conn, OWNER, request)
        self.cur.execute.assert_not_called()
        lookup.assert_not_called()

    @patch.dict(os.environ, {"MOBSTER_KLIPY_DEV_ACCOUNT_ID": OWNER, "MOBSTER_KLIPY_DEV_CLIENT_APP_KEY":"dev-test-fixture"}, clear=True)
    @patch("backend.mobster.comment_service.lookup")
    def test_development_owner_comment_stays_pending_and_cannot_be_published(self, lookup):
        gif = {"provider": "klipy", "id": "clap"}
        request = {"action":"create", "postId":POST, "commentId":COMMENT, "body":"", "gif":gif}
        self.cur.fetchone.side_effect = [(AUTHOR,), None, None, ("pending",)]
        self.assertEqual(change_comment(self.conn, OWNER, request)["state"], "pending")
        self.cur.reset_mock(side_effect=True)
        self.cur.fetchone.side_effect = [(OWNER,), None, None]
        with self.assertRaisesRegex(ValueError, "GIF source is not available"):
            change_comment(self.conn, AUTHOR, request)
        self.cur.reset_mock(side_effect=True)
        self.cur.fetchone.side_effect = [(1,), (POST,OWNER,"pending",None,None,None,"klipy","clap"),
                                        (AUTHOR,), (1,)]
        with self.assertRaisesRegex(ValueError, "independent client inspection"):
            review_comment(self.conn, AUTHOR, {"commentId": COMMENT, "decision":"approved",
                "reviewedGif": gif})
        lookup.assert_not_called()
        self.assertFalse(any("INSERT INTO mobster_comment_review" in call.args[0]
            for call in self.cur.execute.call_args_list))

    @patch.dict(os.environ, {}, clear=True)
    @patch("backend.mobster.comment_service.lookup")
    def test_direct_gif_is_disabled_by_default(self, lookup):
        self.cur.fetchone.side_effect = [(AUTHOR,), None, None]
        with self.assertRaisesRegex(ValueError, "GIF source is not available"):
            change_comment(self.conn, OWNER, {"action":"create", "postId":POST, "commentId":COMMENT,
                "body":"", "gif":{"provider":"klipy","id":"clap"}})
        lookup.assert_not_called()
        self.assertFalse(any("INSERT INTO mobster_post_comment" in c.args[0]
            for c in self.cur.execute.call_args_list))

    @patch.dict(os.environ, {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1", "MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY":"prod-test-fixture"}, clear=True)
    @patch("backend.mobster.comment_service.lookup")
    def test_direct_gif_review_requires_exact_independently_inspected_id(self, lookup):
        for review in (None, {"provider":"klipy","id":"other"}, {"provider":"gifs_so","id":"clap"}):
            self.cur.reset_mock(side_effect=True)
            self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending",None,None,None,"klipy","clap"),
                                            (OWNER,), (1,)]
            payload = {"commentId":COMMENT, "decision":"approved"}
            if review is not None:
                payload["reviewedGif"] = review
            with self.assertRaisesRegex(ValueError, "independent client inspection"):
                review_comment(self.conn, OWNER, payload)
            self.assertFalse(any("INSERT INTO mobster_comment_review" in call.args[0]
                for call in self.cur.execute.call_args_list))
        self.cur.reset_mock(side_effect=True)
        self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending",None,None,None,"klipy","clap"),
                                        (OWNER,), (1,)]
        result = review_comment(self.conn, OWNER, {"commentId":COMMENT, "decision":"approved",
            "reviewedGif":{"provider":"klipy","id":"clap"}})
        self.assertEqual(result["state"], "approved")
        lookup.assert_not_called()
        self.assertTrue(any("UPDATE mobster_post_comment SET state" in call.args[0] for call in self.cur.execute.call_args_list))

    @patch("backend.mobster.comment_service.lookup", return_value=None)
    def test_removed_provider_gif_cannot_be_approved(self, lookup):
        self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending",None,None,None,"gifs_so","gone"),
                                        (OWNER,), (1,)]
        with self.assertRaisesRegex(ValueError, "GIF is no longer available"):
            review_comment(self.conn, OWNER, {"commentId":COMMENT, "decision":"approved"})
        lookup.assert_called_once_with("gifs_so", "gone")
        self.assertFalse(any("INSERT INTO mobster_comment_review" in call.args[0]
            for call in self.cur.execute.call_args_list))

    def test_create_rejects_existing_gallery_submission_id(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), (1,)]
        with self.assertRaisesRegex(ValueError, "comment submission unavailable"):
            change_comment(self.conn, OWNER, {"action":"create","postId":POST,
                "commentId":COMMENT,"body":"Hello"})
        self.assertFalse(any("INSERT INTO mobster_post_comment" in call.args[0]
                             for call in self.cur.execute.call_args_list))

    def test_read_hides_other_pending_comments(self):
        self.cur.fetchone.side_effect = [(AUTHOR,), (0,)]
        self.cur.fetchall.return_value = []
        result = list_comments(self.conn, OWNER, POST)
        self.assertEqual(result["commentCount"], 0)
        sql, args = next(call.args for call in self.cur.execute.call_args_list
                         if "SELECT c.comment_id, c.author_id" in call.args[0])
        self.assertIn("c.state = 'pending' AND c.author_id = %s", sql)
        self.assertEqual(args, [POST,OWNER,OWNER,OWNER,21])

    def test_delete_only_own_comment(self):
        change_comment(self.conn, OWNER, {"action":"remove","commentId":COMMENT})
        self.assertEqual(self.cur.execute.call_args.args[1], (OWNER,COMMENT))

    def test_foreign_comment_deletion_is_not_success(self):
        self.cur.fetchone.return_value = None
        with self.assertRaisesRegex(ValueError, "comment unavailable"):
            change_comment(self.conn, OWNER, {"action":"remove","commentId":COMMENT})

    def test_review_requires_moderator(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ModeratorAccessDenied):
            review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})

    def test_no_self_review(self):
        self.cur.fetchone.side_effect = [(1,), (POST,OWNER,"pending",None,None,None,None,None)]
        with self.assertRaises(ModeratorAccessDenied):
            review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})

    def test_approval_notifies_only_after_review(self):
        self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending",None,None,None,None,None), (OWNER,), (1,)]
        result = review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})
        self.assertEqual(result["state"], "approved")
        self.assertTrue(any("UPDATE mobster_post_comment SET state" in call.args[0] for call in self.cur.execute.call_args_list))
        self.conn.commit.assert_not_called()

    def test_approval_rejects_inactive_author_without_notification(self):
        self.cur.fetchone.side_effect = [(1,), (POST,AUTHOR,"pending",None,None,None,None,None), (OWNER,), None]
        with self.assertRaisesRegex(ValueError, "comment author unavailable"):
            review_comment(self.conn, OWNER, {"commentId":COMMENT,"decision":"approved"})
        self.assertFalse(any("UPDATE mobster_post_comment SET state" in call.args[0] for call in self.cur.execute.call_args_list))
        self.assertFalse(any("INSERT INTO mobster_comment_review" in call.args[0]
                             for call in self.cur.execute.call_args_list))

    def test_attachment_types_share_one_query_and_preserve_contract(self):
        other = "55555555-5555-4555-8555-555555555555"
        empty = "66666666-6666-4666-8666-666666666666"
        self.cur.fetchall.return_value = [(COMMENT, POST, "image/jpeg", False),
                                          (other, other, "image/webp", True)]
        items = [{"commentId": key} for key in (COMMENT, other, empty)]
        _annotate_attachments(self.cur, items)
        self.assertEqual(items[0]["attachment"], {"assetId": POST, "mimeType": "image/jpeg"})
        self.assertEqual(items[1]["attachment"], {"assetId": other, "mimeType": "image/webp", "source": "comment_gallery"})
        self.assertIsNone(items[2]["attachment"])
        self.cur.execute.assert_called_once()
        sql, params = self.cur.execute.call_args.args
        self.assertIn("UNION ALL", sql)
        self.assertIn("m.object_version IS NOT NULL", sql)
        self.assertIn("u.state='verified'", sql)
        self.assertEqual(params, ([COMMENT, other, empty], [COMMENT, other, empty]))

    def test_empty_page_skips_attachment_query(self):
        _annotate_attachments(self.cur, [])
        self.cur.execute.assert_not_called()
