import unittest
from unittest.mock import MagicMock
from mobster.creator_cloud_onboarding import CloudConsentError, begin_cloudflare_consent
from mobster.creator_cloud_store import CredentialVault, CreatorCloudStore, _context, _state_digest


class CreatorCloudStoreTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    OTHER = "00000000-0000-0000-0000-000000000002"

    def setUp(self):
        self.vault = CredentialVault(b"k" * 32)
        self.db = MagicMock()
        self.db.__enter__.return_value = self.db
        self.cur = self.db.cursor.return_value.__enter__.return_value
        self.store = CreatorCloudStore(lambda: self.db, self.vault)

    def test_vault_randomized_and_owner_bound(self):
        context = _context("connection", self.OWNER, "cloudflare_r2", "provider-id")
        value = {"refresh_token": "test-secret"}
        a = self.vault.seal(value, context=context)
        b = self.vault.seal(value, context=context)
        self.assertNotEqual(a, b)
        self.assertNotIn(b"test-secret", a)
        self.assertEqual(self.vault.open(a, context=context), value)
        with self.assertRaises(CloudConsentError):
            self.vault.open(a, context=_context("connection", self.OTHER, "cloudflare_r2", "provider-id"))
        with self.assertRaises(CloudConsentError):
            self.vault.open(a[:-1] + bytes([a[-1] ^ 1]), context=context)

    def test_attempt_state_not_stored_in_plaintext(self):
        attempt = begin_cloudflare_consent(self.OWNER, client_id="test",
            redirect_uri="https://example.com/callback", scopes=["account.read"])
        self.store.save_attempt(attempt)
        sql, params = self.cur.execute.call_args.args
        digest, owner, sealed = params
        self.assertEqual(digest, _state_digest(attempt.state))
        self.assertNotEqual(digest, attempt.state)
        self.assertEqual(owner, self.OWNER)
        self.assertEqual(self.vault.open(sealed,
            context=_context("attempt", owner, "cloudflare_r2", digest)), attempt.verifier)
        self.assertIn("ON CONFLICT", sql)

    def test_consume_uses_delete_and_commits_before_return(self):
        state = "a" * 43
        digest = _state_digest(state)
        sealed = self.vault.seal("verifier", context=_context("attempt", self.OWNER, "cloudflare_r2", digest))
        self.cur.fetchone.side_effect = [(self.OWNER, sealed), None]
        self.assertEqual(self.store.consume_attempt(state), (self.OWNER, "verifier"))
        self.assertIn("DELETE FROM", self.cur.execute.call_args.args[0])
        self.assertIn("expires_at>clock_timestamp()", self.cur.execute.call_args.args[0])
        self.db.__exit__.assert_called_once()
        with self.assertRaises(CloudConsentError):
            self.store.consume_attempt(state)

    def test_missing_or_cross_account_connection_is_not_read(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(CloudConsentError):
            self.store.read_credentials(self.OTHER, self.OWNER)
        sql, params = self.cur.execute.call_args.args
        self.assertIn("owner_account_id=%s", sql)
        self.assertEqual(params, (self.OTHER, self.OWNER))

    def test_list_returns_no_credentials_or_readiness_claim(self):
        self.cur.fetchall.return_value = [(self.OWNER, "cloudflare_r2", "authorized")]
        result = self.store.list_connections(self.OWNER)
        self.assertEqual(result, [{"connectionId": self.OWNER, "provider": "cloudflare_r2",
            "state": "authorized", "publicUploadAvailable": False}])

    def test_revoke_erases_ciphertext_only_for_owner(self):
        self.cur.rowcount = 1
        self.assertTrue(self.store.revoke_local(self.OWNER, self.OTHER))
        sql, params = self.cur.execute.call_args.args
        self.assertIn("sealed_credentials=NULL", sql)
        self.assertEqual(params, (self.OWNER, self.OTHER))
