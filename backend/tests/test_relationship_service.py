import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.relationship_service import set_follow

OWNER = "11111111-1111-4111-8111-111111111111"
TARGET = "22222222-2222-4222-8222-222222222222"

class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_invalid_payloads_fail_before_db(self):
        for payload in ({"targetId": OWNER, "following": True},
                        {"targetId": TARGET, "following": "true"},
                        {"targetId": TARGET, "following": True, "owner": TARGET}):
            with self.assertRaises(ValueError):
                set_follow(self.conn, OWNER, payload)
        self.conn.cursor.assert_not_called()

    @patch("backend.mobster.relationship_service.emit_new_follower")
    def test_new_follow_notifies_in_same_transaction(self, emit):
        self.cur.fetchone.side_effect = [(1,), (OWNER,), (3,)]
        result = set_follow(self.conn, OWNER, {"targetId": TARGET, "following": True})
        self.assertTrue(result["following"])
        self.assertEqual(result["followerCount"], 3)
        self.assertIn("account_block", self.cur.execute.call_args.args[0])
        emit.assert_called_once_with(self.conn, TARGET, OWNER)
        self.conn.commit.assert_not_called()

    @patch("backend.mobster.relationship_service.emit_new_follower")
    def test_duplicate_follow_does_not_notify(self, emit):
        self.cur.fetchone.side_effect = [(1,), None, (3,)]
        self.assertTrue(set_follow(self.conn, OWNER, {"targetId": TARGET, "following": True})["following"])
        emit.assert_not_called()

    @patch("backend.mobster.relationship_service.emit_new_follower")
    def test_unavailable_target_rejected(self, emit):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ValueError):
            set_follow(self.conn, OWNER, {"targetId": TARGET, "following": True})
        self.assertIn("account_block", self.cur.execute.call_args.args[0])
        emit.assert_not_called()

    @patch("backend.mobster.relationship_service.emit_new_follower")
    def test_unfollow_is_idempotent_and_owner_scoped(self, emit):
        self.cur.fetchone.return_value = (2,)
        result = set_follow(self.conn, OWNER, {"targetId": TARGET, "following": False})
        self.assertFalse(result["following"])
        self.assertEqual(result["followerCount"], 2)
        sql, params = self.cur.execute.call_args_list[-2].args
        self.assertIn("follower_account_id = %s AND followed_account_id = %s", sql)
        self.assertEqual(params, (OWNER, TARGET))
        emit.assert_not_called()

    @patch("backend.mobster.relationship_service.emit_new_follower")
    def test_unfollow_does_not_disclose_unavailable_target_counts(self, emit):
        self.cur.fetchone.return_value = None
        result = set_follow(self.conn, OWNER, {"targetId": TARGET, "following": False})
        self.assertNotIn("followerCount", result)
        self.assertFalse(result["following"])
        emit.assert_not_called()
