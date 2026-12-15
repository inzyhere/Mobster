import unittest
from unittest.mock import Mock
from mobster.rate_limit import DatabaseRateLimitMiddleware


class CreatorStorageRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.app = Mock(return_value=[b"ok"])
        self.middleware = DatabaseRateLimitMiddleware(self.app, Mock(), b"k"*32)
        self.middleware._consume_many = Mock(return_value=(True, 1))

    def call(self, path, method="POST"):
        start = Mock()
        result = self.middleware({"PATH_INFO":path,"REQUEST_METHOD":method,
                                  "REMOTE_ADDR":"192.0.2.1"},start)
        return result,start

    def test_part_grants_have_separate_budget(self):
        self.call("/me/storage/uploads/id/part")
        args = self.middleware._consume_many.call_args.args[0]
        self.assertEqual(args[0][1:], (120,60))
        self.app.assert_called_once()

    def test_publication_has_global_budget(self):
        self.call("/me/storage/uploads/id/publish")
        self.assertEqual(self.middleware._consume_many.call_count,1)
        self.assertEqual(self.middleware._consume_many.call_args.args[0][-1],
            (self.middleware._bucket_key("creator-publication-global","all"),6,60))

    def test_global_budget_exhausted_blocks_publication(self):
        self.middleware._consume_many.return_value = (False,42)
        _,start = self.call("/me/storage/uploads/id/publish")
        self.assertEqual(start.call_args.args[0],"429 Too Many Requests")
        self.app.assert_not_called()

    def test_creator_routes_fail_closed_if_rate_database_unavailable(self):
        self.middleware._consume_many.side_effect = RuntimeError("unavailable")
        for path,method in (("/me/storage/uploads","POST"),
                            ("/me/uploads/policy","GET"),
                            ("/storage/cloudflare/callback","GET")):
            with self.subTest(path=path):
                _,start = self.call(path,method)
                self.assertEqual(start.call_args.args[0],"503 Service Unavailable")
        self.app.assert_not_called()
