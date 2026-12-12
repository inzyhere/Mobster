import unittest
from backend.mobster.feed_continuation import ProviderContinuation, InvalidContinuation, ranked_cursor_scope


class FeedContinuationTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.codec = ProviderContinuation(b"x" * 32, lambda: self.now)
        self.scope = self.codec.scope("openverse", "music", "jazz", "account-a")

    def test_shared_workers_and_tampering(self):
        token = self.codec.issue(self.scope, 2)
        worker = ProviderContinuation(b"x" * 32, lambda: self.now)
        self.assertEqual(worker.resolve(token, self.scope), 2)
        changed = ("A" if token[0] != "A" else "B") + token[1:]
        with self.assertRaises(InvalidContinuation):
            worker.resolve(changed, self.scope)

    def test_expiry(self):
        token = self.codec.issue(self.scope, 2, ttl=60)
        self.now += 60
        with self.assertRaises(InvalidContinuation):
            self.codec.resolve(token, self.scope)

    def test_scope_cannot_cross_query_provider_surface_or_owner(self):
        token = self.codec.issue(self.scope, 2)
        for scope in [
            self.codec.scope("openverse", "music", "rock", "account-a"),
            self.codec.scope("other", "music", "jazz", "account-a"),
            self.codec.scope("openverse", "home", "jazz", "account-a"),
            self.codec.scope("openverse", "music", "jazz", "account-b"),
        ]:
            with self.assertRaises(InvalidContinuation):
                self.codec.resolve(token, scope)

    def test_native_ranked_cursor_is_session_bound_even_for_guests(self):
        self.assertNotEqual(ranked_cursor_scope("home", "guest-a", None, None),
                            ranked_cursor_scope("home", "guest-b", None, None))
        self.assertNotEqual(ranked_cursor_scope("music", "session-a", "account-a", "jazz"),
                            ranked_cursor_scope("music", "session-a", "account-a", "rock"))
