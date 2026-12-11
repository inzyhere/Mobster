import unittest
from unittest.mock import MagicMock, patch
from mobster.auth_readiness import auth_schema_status


class AuthReadinessTests(unittest.TestCase):
    @patch("mobster.auth_readiness.migration_status")
    def test_legacy_counts_do_not_claim_readiness(self, ledger):
        ledger.return_value = {"pending": [20,21], "unknown": [],
                               "checksumMismatch": [], "unchecked": [15], "ready": False}
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = (3,0,0,0,0,0,3,0)
        result = auth_schema_status(conn)
        self.assertEqual(result["legacyPasswordAccounts"],3)
        self.assertFalse(result["ready"])
        conn.commit.assert_not_called()

    @patch("mobster.auth_readiness.migration_status")
    def test_inconsistent_ledger_fails_before_identity_query(self, ledger):
        ledger.return_value = {"pending": [20], "unknown": [], "checksumMismatch": [19]}
        conn = MagicMock()
        self.assertFalse(auth_schema_status(conn)["ready"])
        conn.cursor.assert_not_called()

    @patch("mobster.auth_readiness.migration_status")
    def test_native_identity_mismatch_fails_readiness(self, ledger):
        ledger.return_value = {"pending": [], "unknown": [], "checksumMismatch": [],
                               "unchecked": [], "ready": True}
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = (0,0,1,0,0)
        self.assertFalse(auth_schema_status(conn)["ready"])
        cur.fetchone.return_value = (0,0,0,0,0)
        self.assertTrue(auth_schema_status(conn)["ready"])
