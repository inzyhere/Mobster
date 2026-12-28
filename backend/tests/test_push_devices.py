import hashlib
import unittest
from unittest.mock import MagicMock
from backend.mobster.push_devices import register, revoke, registration_status

ACCOUNT = "10000000-0000-4000-8000-000000000001"
SESSION = "10000000-0000-4000-8000-000000000002"
OTHER = "10000000-0000-4000-8000-000000000003"
BINDING = "10000000-0000-4000-8000-000000000004"
BEARER = "a" * 48


class PushDeviceTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.cur = self.db.cursor.return_value.__enter__.return_value

    def register(self):
        return register(self.db, ACCOUNT, BEARER, {"action":"register","token":"sample-token"})

    def test_registration_checks_session_without_category_preferences(self):
        self.cur.fetchone.side_effect = [(SESSION,), None, (BINDING,)]
        self.assertEqual(self.register(), {"registered":True,"bindingId":BINDING})
        sql, args = self.cur.execute.call_args_list[0].args
        self.assertIn("FOR UPDATE OF s", sql)
        self.assertEqual(args, (ACCOUNT, hashlib.sha256(BEARER.encode()).digest()))
        self.assertNotIn(BEARER, str(self.cur.execute.call_args_list))
        self.db.commit.assert_not_called()

    def test_token_claim_cannot_transfer_between_sessions(self):
        self.cur.fetchone.side_effect = [(SESSION,), (OTHER,)]
        self.assertEqual(self.register(), {"registered":False,"reason":"registration_unavailable"})
        self.assertEqual(self.cur.execute.call_count, 3)

    def test_invalid_session_fails_before_claim(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(PermissionError):
            self.register()
        self.assertEqual(self.cur.execute.call_count, 1)

    def test_client_cannot_supply_account_or_session(self):
        for field in ("accountId", "sessionId"):
            with self.assertRaises(ValueError):
                register(self.db, ACCOUNT, BEARER, {"action":"register","token":"sample",field:OTHER})
        self.db.cursor.assert_not_called()

    def test_invalid_token_is_rejected(self):
        for value in ("", "a b", "a\n", "a"*4097, 1):
            with self.assertRaises(ValueError):
                register(self.db, ACCOUNT, BEARER, {"action":"register","token":value})
        self.db.cursor.assert_not_called()

    def test_revocation_requires_current_session_and_binding(self):
        self.cur.fetchone.return_value = (SESSION,)
        self.assertEqual(revoke(self.db, ACCOUNT, BEARER,
                        {"action":"revoke","bindingId":BINDING}), {"accepted":True})
        sql, args = self.cur.execute.call_args.args
        self.assertIn("session_id=%s AND binding_id=%s", sql)
        self.assertEqual(args, (SESSION,BINDING))

    def test_status_is_current_session_only_and_no_token_or_binding_disclosed(self):
        for registered in (True, False):
            self.cur.reset_mock()
            self.cur.fetchone.side_effect = [(SESSION,), (registered,)]
            self.assertEqual(registration_status(self.db, ACCOUNT, BEARER), {"registered": registered})
            self.assertEqual(self.cur.execute.call_args.args[1], (SESSION,))
            self.assertIn("WHERE session_id=%s", self.cur.execute.call_args.args[0])
            self.assertNotIn("registration_token", self.cur.execute.call_args.args[0])
        self.db.commit.assert_not_called()

    def test_status_rejects_stale_session_before_query(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(PermissionError):
            registration_status(self.db, ACCOUNT, BEARER)
        self.assertEqual(self.cur.execute.call_count, 1)
