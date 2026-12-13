import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from mobster.creator_cloud_api import CreatorCloudService, verified_single_account, dispatch, OPTIONS
from mobster.creator_cloud_onboarding import CloudConsentError


class CreatorCloudApiTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"
    SUBJECT = "a" * 32

    def setUp(self):
        self.store = Mock()
        self.store.consume_attempt.return_value = (self.OWNER, "verifier")
        self.exchange = Mock(return_value={"access_token":"access","refresh_token":"refresh","expires_in":600})
        self.verify = Mock(return_value=self.SUBJECT)
        self.service = CreatorCloudService(self.store, client_id="id", client_secret="secret",
            redirect_uri="https://example.com/v1/storage/cloudflare/callback",
            scopes=["account.read","offline_access"], exchange=self.exchange, verify_account=self.verify)

    def test_start_persists_before_return(self):
        result = self.service.start(self.OWNER)
        attempt = self.store.save_attempt.call_args.args[0]
        self.assertEqual(result["authorizationUrl"], attempt.authorization_url)
        self.assertEqual(attempt.owner_account_id, self.OWNER)
        self.assertEqual(result["expiresInSeconds"], 600)

    def test_callback_uses_persisted_owner_and_provider_verified_account(self):
        self.service.callback(urlencode({"state":"state","code":"code"}))
        self.store.consume_attempt.assert_called_once_with("state")
        self.verify.assert_called_once_with("access")
        args = self.store.save_authorization.call_args.args
        self.assertEqual(args[:3], (self.OWNER,"cloudflare_r2",self.SUBJECT))
        self.assertIn("expires_at", args[3])

    def test_replayed_or_expired_attempt_stops_before_exchange(self):
        self.store.consume_attempt.side_effect = CloudConsentError("expired")
        with self.assertRaises(CloudConsentError):
            self.service.callback("state=state&code=code")
        self.exchange.assert_not_called()

    def test_duplicate_state_and_injected_owner_rejected(self):
        for query in ("state=a&state=b&code=c", "state=a&code=b&owner=other"):
            with self.assertRaises(CloudConsentError):
                self.service.callback(query)
        self.store.consume_attempt.assert_not_called()

    def test_denied_consent_consumes_state_without_token_exchange(self):
        with self.assertRaises(CloudConsentError):
            self.service.callback("state=state&error=access_denied")
        self.store.consume_attempt.assert_called_once()
        self.exchange.assert_not_called()

    def test_account_verification_rejects_ambiguous_access(self):
        get = Mock()
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"success":True,
            "result":[{"id":self.SUBJECT}], "result_info":{"total_count":2}}
        with self.assertRaises(CloudConsentError):
            verified_single_account("access", http_get=get)
        get.return_value.json.return_value["result_info"]["total_count"] = 1
        self.assertEqual(verified_single_account("access", http_get=get), self.SUBJECT)
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    def test_disabled_options_do_not_advertise_connect(self):
        api = Mock()
        api._account_id.return_value = self.OWNER
        with patch.object(CreatorCloudService, "from_environment", return_value=None):
            dispatch(api, {"PATH_INFO":OPTIONS,"REQUEST_METHOD":"GET"}, Mock(), "request")
        payload = api._response.call_args.args[2]
        self.assertTrue(all(not p["connectAvailable"] for p in payload["options"]))
        self.assertEqual(payload["connections"], [])

    def test_configuration_requires_public_versioned_callback(self):
        config = {"MOBSTER_CREATOR_CLOUD_CONSENT_ENABLED":"true",
                  "MOBSTER_CF_OAUTH_CLIENT_ID":"id",
                  "MOBSTER_CF_OAUTH_CLIENT_SECRET":"secret",
                  "MOBSTER_CF_OAUTH_SCOPES":"account.read offline_access",
                  "MOBSTER_CF_OAUTH_REDIRECT_URI":"https://example.com/v1/storage/cloudflare/callback"}
        with patch.dict("os.environ",config,clear=True), patch(
                "mobster.creator_cloud_api.CredentialVault.from_environment",return_value=Mock()):
            self.assertIsNotNone(CreatorCloudService.from_environment(Mock()))
            with patch.dict("os.environ",{"MOBSTER_CF_OAUTH_REDIRECT_URI":
                                          "https://example.com/storage/cloudflare/callback"}):
                self.assertIsNone(CreatorCloudService.from_environment(Mock()))
