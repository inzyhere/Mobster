"""Fail-closed existing provider rate budgets without affecting direct KLIPY."""
import json
import unittest
from unittest.mock import Mock

from mobster.rate_limit import DatabaseRateLimitMiddleware
from mobster.db_pool import DatabasePoolUnavailable


class CommentGifRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.app = Mock(return_value=[b"ok"])
        self.middleware = DatabaseRateLimitMiddleware(self.app, Mock(), b"x" * 32)
        self.consume = Mock()
        self.middleware._consume_many = self.consume

    def call(self, path):
        start = Mock()
        body = self.middleware({"PATH_INFO": path, "REQUEST_METHOD": "GET",
                                "REMOTE_ADDR": "192.0.2.3"}, start)
        return body, start

    def test_provider_routes_fail_closed_if_limiter_breaks(self):
        self.consume.side_effect = RuntimeError("private connection secret")
        for route in ("/community/comment-gifs/search", "/community/comment-gifs/item"):
            body, start = self.call(route)
            self.assertEqual(start.call_args.args[0], "503 Service Unavailable")
            self.assertEqual(dict(start.call_args.args[1])["Retry-After"], "2")
            self.assertEqual(dict(start.call_args.args[1])["Cache-Control"], "no-store")
            self.assertEqual(json.loads(body[0])["code"], "comment_gif_unavailable")
            self.assertNotIn(b"secret", body[0])
        self.app.assert_not_called()
        self.assertEqual(self.consume.call_count, 2)

    def test_pool_backpressure_remains_closed(self):
        self.consume.side_effect = DatabasePoolUnavailable("secret")
        body, start = self.call("/community/comment-gifs/item")
        self.assertEqual(start.call_args.args[0], "503 Service Unavailable")
        self.assertEqual(json.loads(body[0])["code"], "database_unavailable")
        self.app.assert_not_called()

    def test_existing_admission_and_direct_client_unchanged(self):
        self.consume.return_value = (False, 17)
        body, start = self.call("/community/comment-gifs/search")
        self.assertEqual(start.call_args.args[0], "429 Too Many Requests")
        self.assertEqual(dict(start.call_args.args[1])["Retry-After"], "17")
        self.app.assert_not_called()
        self.consume.return_value = (True, 17)
        self.assertEqual(self.call("/community/comment-gifs/item")[0], [b"ok"])
        self.consume.assert_called()
        self.consume.reset_mock()
        self.assertEqual(self.call("/community/comment-gifs/client-config")[0], [b"ok"])
        self.consume.assert_not_called()
