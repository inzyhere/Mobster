"""Regression checks at the real WSGI rate-limit entry point."""
import json
import unittest
from unittest.mock import Mock

from mobster.rate_limit import DatabaseRateLimitMiddleware


class PrivilegedRateLimitTests(unittest.TestCase):
    # Established route families and proposed default-off administration namespaces.
    CASES = [
        ("/moderation/access", "GET"),
        ("/moderation/safety", "GET"),
        ("/moderation/rights-declarations", "GET"),
        ("/moderation/social-posts", "GET"),
        ("/moderation/asset-rights-declarations", "GET"),
        ("/moderation/catalogue-assets", "GET"),
        ("/moderation/catalogue-assets/123", "PATCH"),
        ("/moderation/reports", "GET"),
        ("/moderation/reports", "POST"),
        ("/moderation/comments", "GET"),
        ("/moderation/comments", "POST"),
        ("/moderation/preview/123", "POST"),
        ("/moderation/comment-media/123", "POST"),
        ("/moderation/live-chat", "GET"),
        ("/moderation/live-chat-reports", "POST"),
        ("/admin", "GET"),
        ("/admin/cases", "GET"),
        ("/admin/cases/123", "DELETE"),
        ("/admin/auth/challenge", "POST"),
        ("/staff/reports", "HEAD"),
        ("/me/credentials", "GET"),
        ("/me/passkeys/opaque", "DELETE"),
        ("/me/factors", "GET"),
        ("/me/factors/enroll", "POST"),
        ("/auth/factors/verify", "POST"),
        ("/auth/totp/verify", "POST"),
        ("/me/security/totp", "GET"),
        ("/me/security/totp/confirm", "POST"),
        ("/me/security/sessions/123", "DELETE"),
        ("/auth/username-sessions", "POST"),
        ("/auth/passkeys/authentication/verify", "POST"),
        ("/auth/refresh", "POST"),
    ]

    def setUp(self):
        self.application = Mock(return_value=[b"ok"])
        self.middleware = DatabaseRateLimitMiddleware(self.application, Mock(), b"k" * 32)
        self.middleware._consume_many = Mock(return_value=(True, 3))

    def call(self, path, method):
        start = Mock()
        body = self.middleware({"PATH_INFO": path, "REQUEST_METHOD": method,
                                "REMOTE_ADDR": "192.0.2.2"}, start)
        return body, start

    def test_every_sensitive_method_is_metered(self):
        for path, method in self.CASES:
            with self.subTest(path=path, method=method):
                self.middleware._consume_many.reset_mock()
                self.application.reset_mock()
                self.call(path, method)
                self.middleware._consume_many.assert_called_once()
                self.application.assert_called_once()

    def test_dependency_failure_never_dispatches_privileged_or_identity_routes(self):
        self.middleware._consume_many.side_effect = RuntimeError("synthetic secret sentinel")
        for path, method in self.CASES:
            with self.subTest(path=path, method=method):
                body, start = self.call(path, method)
                status, headers = start.call_args.args
                self.assertEqual(status, "503 Service Unavailable")
                self.assertEqual(dict(headers)["Cache-Control"], "no-store")
                self.assertEqual(dict(headers)["Retry-After"], "2")
                self.assertEqual(json.loads(body[0])["status"], 503)
                self.assertNotIn(b"synthetic secret sentinel", body[0])
        self.application.assert_not_called()

    def test_exhaustion_sets_retry_without_dispatch(self):
        self.middleware._consume_many.return_value = (False, 17)
        for path, method in self.CASES:
            with self.subTest(path=path, method=method):
                body, start = self.call(path, method)
                self.assertEqual(start.call_args.args[0], "429 Too Many Requests")
                self.assertEqual(dict(start.call_args.args[1])["Retry-After"], "17")
                self.assertEqual(json.loads(body[0])["code"], "rate_limited")
        self.application.assert_not_called()

    def test_options_and_unrelated_public_read_do_not_charge(self):
        for path, method in [("/admin/cases", "OPTIONS"), ("/topics", "GET"),
                             ("/administration-not-a-route", "GET")]:
            self.call(path, method)
        self.middleware._consume_many.assert_not_called()
        self.assertEqual(self.application.call_count, 3)

    def test_preauth_buckets_do_not_trust_client_role_or_object_id(self):
        first = {"PATH_INFO": "/admin/cases/123", "REQUEST_METHOD": "PATCH",
                 "REMOTE_ADDR": "192.0.2.2", "HTTP_X_ROLE": "admin"}
        second = dict(first, PATH_INFO="/admin/cases/456", HTTP_X_ROLE="owner")
        self.middleware(first, Mock())
        self.middleware(second, Mock())
        self.assertEqual(self.middleware._consume_many.call_args_list[0],
                         self.middleware._consume_many.call_args_list[1])

    def test_ordinary_reporting_is_not_privileged(self):
        self.call("/community/reports", "POST")
        self.assertEqual(self.middleware._consume_many.call_args.args[0][0][0],
                         self.middleware._bucket_key("content-report", "192.0.2.2"))
        self.application.assert_called_once()
