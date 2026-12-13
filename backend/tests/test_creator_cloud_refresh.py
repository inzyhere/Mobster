import unittest
from unittest.mock import MagicMock, Mock
from mobster.creator_cloud_onboarding import (
    CloudConsentError, CloudReauthorizationRequired, refresh_cloudflare_credentials,
)
from mobster.creator_cloud_store import CredentialVault, CreatorCloudStore, _context


class CreatorCloudRefreshTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CONNECTION = "00000000-0000-0000-0000-000000000002"
    SUBJECT = "a" * 32

    def setUp(self):
        self.vault = CredentialVault(b"k" * 32)
        self.db = MagicMock()
        self.db.__enter__.return_value = self.db
        self.cur = self.db.cursor.return_value.__enter__.return_value
        self.store = CreatorCloudStore(lambda: self.db, self.vault)
        self.context = _context("connection", self.OWNER, "cloudflare_r2", self.SUBJECT)

    def load(self, expires):
        self.cur.fetchone.return_value = ("cloudflare_r2", self.SUBJECT,
            self.vault.seal({"access_token":"old","refresh_token":"refresh",
                             "expires_at":expires}, context=self.context))

    def test_fresh_token_not_rotated(self):
        self.load(1000)
        refresh = Mock()
        result = self.store.refresh_authorization(self.OWNER, self.CONNECTION, refresh, now=1)
        self.assertEqual(result[2]["access_token"], "old")
        refresh.assert_not_called()
        self.assertIn("FOR UPDATE OF c", self.cur.execute.call_args.args[0])

    def test_rotation_persists_before_return(self):
        self.load(1)
        refresh = Mock(return_value={"access_token":"new","refresh_token":"new-refresh","expires_in":600})
        result = self.store.refresh_authorization(self.OWNER, self.CONNECTION, refresh, now=10)
        refresh.assert_called_once_with("refresh")
        params = self.cur.execute.call_args.args[1]
        self.assertEqual(params[1:], (self.OWNER,self.CONNECTION))
        self.assertEqual(self.vault.open(params[0], context=self.context), result[2])
        self.assertEqual(result[2]["expires_at"],610)
        self.db.__exit__.assert_called_once()

    def test_invalid_grant_erases_credentials(self):
        self.load(1)
        with self.assertRaises(CloudReauthorizationRequired):
            self.store.refresh_authorization(self.OWNER, self.CONNECTION,
                Mock(side_effect=CloudReauthorizationRequired("expired")), now=10)
        self.assertIn("sealed_credentials=NULL", self.cur.execute.call_args.args[0])
        self.db.__exit__.assert_called_once()

    def test_other_account_has_no_provider_call(self):
        self.cur.fetchone.return_value = None
        refresh = Mock()
        with self.assertRaises(CloudConsentError):
            self.store.refresh_authorization(self.OWNER,self.CONNECTION,refresh)
        refresh.assert_not_called()

    def test_refresh_protocol(self):
        post = Mock()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"access_token":"new","refresh_token":"rotated",
            "expires_in":600,"token_type":"Bearer"}
        result = refresh_cloudflare_credentials(client_id="id",client_secret="secret",
            refresh_token="old",http_post=post)
        self.assertEqual(result["refresh_token"],"rotated")
        self.assertEqual(post.call_args.kwargs["data"],{"grant_type":"refresh_token","refresh_token":"old"})
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_explicit_rejection_and_transient_failure_differ(self):
        post = Mock()
        post.return_value.status_code = 400
        post.return_value.json.return_value = {"error":"invalid_grant"}
        with self.assertRaises(CloudReauthorizationRequired):
            refresh_cloudflare_credentials(client_id="id",client_secret="secret",refresh_token="old",http_post=post)
        post.return_value.status_code = 503
        with self.assertRaises(CloudConsentError) as raised:
            refresh_cloudflare_credentials(client_id="id",client_secret="secret",refresh_token="old",http_post=post)
        self.assertNotIsInstance(raised.exception,CloudReauthorizationRequired)
