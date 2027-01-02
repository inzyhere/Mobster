"""Activity writes are not authentication decisions."""
import hashlib
import unittest
from unittest.mock import MagicMock

from backend.mobster.auth_service import PasswordAuthService


class AuthActivityTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.cur = self.db.cursor.return_value.__enter__.return_value
        self.token = "a" * 64

    def authenticate(self, *rows):
        self.cur.fetchone.side_effect = rows
        return PasswordAuthService.authenticate_access_token(self.db, self.token)

    def test_recent_session_only_reads(self):
        self.assertEqual(self.authenticate(("owner", False)), "owner")
        self.assertEqual(self.cur.execute.call_count, 1)
        sql, params = self.cur.execute.call_args.args
        self.assertEqual(params, (hashlib.sha256(self.token.encode()).digest(),))
        self.assertIn("revoked_at IS NULL", sql)
        self.assertIn("access_expires_at > now()", sql)
        self.assertIn("account_status = 'active'", sql)

    def test_missing_session_does_not_write(self):
        self.assertIsNone(self.authenticate(None))
        self.assertEqual(self.cur.execute.call_count, 1)

    def test_due_activity_rechecks_current_credential(self):
        self.assertEqual(self.authenticate(("owner", True), ("owner",)), "owner")
        sql = self.cur.execute.call_args.args[0]
        for gate in ("access_token_sha256 = %s", "revoked_at IS NULL",
                     "access_expires_at > now()", "account_status = 'active'",
                     "last_used_at IS NULL", "interval '60 seconds'",
                     "RETURNING s.account_id"):
            self.assertIn(gate, sql)
        self.assertEqual(self.cur.execute.call_count, 2)

    def test_concurrent_touch_revalidates(self):
        self.assertEqual(self.authenticate(("owner", True), None, ("owner", False)), "owner")
        self.assertEqual(self.cur.execute.call_count, 3)
        self.assertEqual(self.cur.execute.call_args_list[0], self.cur.execute.call_args_list[2])

    def test_concurrent_revocation_or_rotation_is_not_accepted(self):
        self.assertIsNone(self.authenticate(("owner", True), None, None))
        self.assertEqual(self.cur.execute.call_count, 3)

    def test_invalid_token_does_not_open_cursor(self):
        for token in (None, "", "é" * 64, "a" * 2049):
            self.assertIsNone(PasswordAuthService.authenticate_access_token(self.db, token))
        self.db.cursor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
