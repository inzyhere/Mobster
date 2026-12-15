import unittest
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware


class MusicRateLimitTests(unittest.TestCase):
    def test_music_policy(self):
        policy = DatabaseRateLimitMiddleware._policy
        self.assertEqual(policy("/music/playlists", "POST"), ("music-write", 30, 60))
        self.assertEqual(policy("/music/library/saved", "GET"), ("music-read", 90, 60))
        self.assertEqual(policy("/music/discover/openverse", "GET"), ("music-open", 6, 60))
        self.assertIsNone(policy("/feed", "GET"))

    def test_open_music_shared_quota(self):
        calls, statuses = [], []
        def consume(buckets):
            calls.extend((limit, window) for _, limit, window in buckets)
            return False, 60
        middleware = DatabaseRateLimitMiddleware(
            lambda *_: self.fail("quota must prevent upstream request"), lambda: None, b"x" * 32)
        middleware._consume_many = consume
        middleware({"PATH_INFO": "/music/discover/openverse", "REQUEST_METHOD": "GET"},
                   lambda status, headers: statuses.append(status))
        self.assertEqual(calls, [(6, 60), (3, 60), (60, 86400)])
        self.assertEqual(statuses, ["429 Too Many Requests"])

    def test_music_feed_fails_closed(self):
        statuses = []
        def consume(*args):
            raise RuntimeError("database unavailable")
        middleware = DatabaseRateLimitMiddleware(
            lambda *_: self.fail("unlimited music request must not pass"), lambda: None, b"x" * 32)
        middleware._consume_many = consume
        middleware({"PATH_INFO": "/feed", "REQUEST_METHOD": "GET", "QUERY_STRING": "surface=music"},
                   lambda status, headers: statuses.append(status))
        self.assertEqual(statuses, ["503 Service Unavailable"])


if __name__ == "__main__":
    unittest.main()
