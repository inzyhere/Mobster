import base64
import hashlib
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock

from mobster.creator_cloud_onboarding import (
    CloudConsentError, begin_cloudflare_consent, exchange_cloudflare_code,
    effective_upload_limit, storage_options,
)


class CreatorCloudOnboardingTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    CALLBACK = "https://example.com/storage/callback"

    def begin(self, **changes):
        config = dict(client_id="client", redirect_uri=self.CALLBACK,
                      scopes=["account.read", "offline_access"])
        config.update(changes)
        return begin_cloudflare_consent(self.OWNER, **config)

    def test_consent_uses_pkce_and_random_state(self):
        one, two = self.begin(), self.begin()
        self.assertNotEqual(one.state, two.state)
        self.assertNotEqual(one.verifier, two.verifier)
        query = parse_qs(urlsplit(one.authorization_url).query)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(one.verifier.encode("ascii")).digest()).decode().rstrip("=")
        self.assertEqual(query["state"], [one.state])
        self.assertEqual(query["code_challenge"], [challenge])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(one.owner_account_id, self.OWNER)
        self.assertNotIn(one.verifier, repr(one))
        self.assertNotIn(one.state, repr(one))

    def test_invalid_callback_and_scopes(self):
        for config in ({"redirect_uri": "http://example.com/callback"},
                       {"redirect_uri": "https://user:pass@example.com/callback"},
                       {"redirect_uri": "https://example.com/callback?extra=1"},
                       {"scopes": []}, {"scopes": ["a b"]}):
            with self.subTest(config=config), self.assertRaises(CloudConsentError):
                self.begin(**config)

    def exchange(self, post):
        return exchange_cloudflare_code(client_id="client", client_secret="secret",
            redirect_uri=self.CALLBACK, code="code", verifier="verifier", http_post=post)

    def test_token_exchange_fixed_host_and_no_redirect(self):
        post = Mock()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "access_token": "access", "refresh_token": "refresh",
            "expires_in": 600, "token_type": "Bearer",
        }
        result = self.exchange(post)
        self.assertEqual(result["refresh_token"], "refresh")
        self.assertEqual(post.call_args.args[0], "https://dash.cloudflare.com/oauth2/token")
        self.assertFalse(post.call_args.kwargs["allow_redirects"])

    def test_missing_refresh_token_fails(self):
        post = Mock()
        post.return_value.status_code = 200
        post.return_value.json.return_value = {
            "access_token": "access", "expires_in": 600, "token_type": "Bearer",
        }
        with self.assertRaises(CloudConsentError):
            self.exchange(post)

    def test_limits_depend_on_actual_capacity(self):
        values = dict(available_bytes=900, reserved_bytes=100, file_limit=1200,
                      processing_limit=850, platform_limit=1000,
                      delivery_verified=True, spending_control_verified=True)
        self.assertEqual(effective_upload_limit(**values), 800)
        for change in ({"available_bytes": None}, {"file_limit": True},
                       {"delivery_verified": False}, {"spending_control_verified": False},
                       {"reserved_bytes": 1000}):
            with self.subTest(change=change):
                self.assertEqual(effective_upload_limit(**(values | change)), 0)

    def test_catalog_does_not_pretend_public_upload_ready(self):
        options = storage_options(cloudflare_ready=True)
        self.assertFalse(options[0]["connectAvailable"])
        self.assertTrue(options[1]["connectAvailable"])
        self.assertTrue(all(not option["publicUploadAvailable"] for option in options))
