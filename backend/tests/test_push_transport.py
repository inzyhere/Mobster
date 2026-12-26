import unittest
import os
import json
from unittest.mock import MagicMock, patch
from backend.mobster.push_transport import FcmTransport, SendResult


NOTICE = "10000000-0000-4000-8000-000000000001"
BINDING = "10000000-0000-4000-8000-000000000002"


class FcmTransportTests(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.response = self.session.post.return_value
        self.response.status_code = 200
        self.response.headers = {}
        self.response.json.return_value = {}
        self.transport = FcmTransport("mobster-test", self.session)

    def send(self):
        return self.transport.send("test-registration", NOTICE, BINDING)

    def test_payload_is_opaque_and_only_targets_one_device(self):
        self.assertEqual(self.send(), SendResult("accepted"))
        args, kwargs = self.session.post.call_args
        self.assertEqual(args[0], "https://fcm.googleapis.com/v1/projects/mobster-test/messages:send")
        self.assertEqual(kwargs["json"]["message"]["data"], {
            "schema": "mobster.native.activity.v1",
            "notificationId": NOTICE, "bindingId": BINDING})
        self.assertEqual(kwargs["json"]["message"]["token"], "test-registration")
        self.assertNotIn("notification", kwargs["json"]["message"])
        self.assertFalse(kwargs["allow_redirects"])

    def test_only_explicit_unregistered_deactivates_token(self):
        self.response.status_code = 404
        self.assertEqual(self.send().status, "configuration_error")
        self.response.json.return_value = {"error": {"details": [{
            "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
            "errorCode": "UNREGISTERED"}]}}
        self.assertEqual(self.send().status, "unregistered")

    def test_quota_and_unavailable_respect_retry_after(self):
        for status in (429, 503):
            self.response.status_code = status
            self.response.headers = {"Retry-After": "120"}
            self.assertEqual(self.send(), SendResult("retry", 120))
        self.response.headers = {}
        self.assertEqual(self.send(), SendResult("retry", 60))

    def test_transport_errors_do_not_expose_tokens(self):
        self.session.post.side_effect = RuntimeError("private credential")
        self.assertEqual(self.send(), SendResult("retry", 60))

    def test_bad_request_does_not_invalidate_token(self):
        self.response.status_code = 400
        self.assertEqual(self.send().status, "rejected")

    def test_invalid_identifier_rejected_before_network(self):
        with self.assertRaises(ValueError):
            self.transport.send("registration", "invalid", BINDING)
        with self.assertRaises(ValueError):
            self.transport.send("has whitespace", NOTICE, BINDING)
        self.session.post.assert_not_called()

    def test_invalid_project_rejected(self):
        with self.assertRaises(ValueError):
            FcmTransport("https://example.com", self.session)

    def test_private_json_environment_loads_dedicated_scoped_credential(self):
        info = {"type":"service_account","project_id":"mobster-test",
                "token_uri":"https://oauth2.googleapis.com/token",
                "client_email":"push@mobster-test.iam.gserviceaccount.com","private_key":"test-only"}
        with patch.dict(os.environ, {"MOBSTER_FCM_SERVICE_ACCOUNT_JSON":json.dumps(info)}), \
             patch("google.oauth2.service_account.Credentials.from_service_account_info") as load, \
             patch("google.auth.transport.requests.AuthorizedSession") as session:
            result = FcmTransport.from_adc("mobster-test")
            load.assert_called_once_with(info, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
            session.assert_called_once_with(load.return_value)
            self.assertIs(result._session,session.return_value)

    def test_bad_config_does_not_expose_credential_or_fall_back(self):
        with patch.dict(os.environ, {"MOBSTER_FCM_SERVICE_ACCOUNT_JSON":"secret-invalid-json"}), \
             patch("google.auth.default") as default:
            with self.assertRaisesRegex(ValueError,"^Invalid configured FCM service credential$"):
                FcmTransport.from_adc("mobster-test")
            default.assert_not_called()

    def test_wrong_project_is_rejected_before_loading_key(self):
        info = {"type":"service_account","project_id":"other-project",
                "token_uri":"https://oauth2.googleapis.com/token",
                "client_email":"push@other-project.iam.gserviceaccount.com"}
        with patch.dict(os.environ, {"MOBSTER_FCM_SERVICE_ACCOUNT_JSON":json.dumps(info)}), \
             patch("google.oauth2.service_account.Credentials.from_service_account_info") as load:
            with self.assertRaisesRegex(ValueError,"^Invalid configured FCM service credential$"):
                FcmTransport.from_adc("mobster-test")
            load.assert_not_called()
