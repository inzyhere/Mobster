import unittest

from backend.mobster.feed_continuation import InvalidContinuation, ProviderContinuation
from backend.mobster.provider_deduplication import DeduplicatingContinuation, MAX_CURSOR_LENGTH


class ProviderDeduplicationTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.codec = DeduplicatingContinuation(b"x" * 32, lambda: self.now)
        self.scope = self.codec.scope("provider", "home", "test", ["account", "session"])

    def test_maximum_state_cross_worker_and_capacity(self):
        seen = set()
        for i in range(200):
            self.assertTrue(self.codec.accept(seen, str(i), "https://example.org/" + str(i)))
        self.assertEqual(len(seen), 400)
        token = self.codec.issue_page(self.scope, 10, seen)
        self.assertLessEqual(len(token), MAX_CURSOR_LENGTH)
        worker = DeduplicatingContinuation(b"x" * 32, lambda: self.now)
        position, restored = worker.resolve_page(token, self.scope)
        self.assertEqual(position, 10)
        self.assertEqual(restored, seen)
        self.assertFalse(worker.accept(restored, "0", "https://example.org/new"))
        self.assertFalse(worker.accept(restored, "new", "https://example.org/0"))
        with self.assertRaises(ValueError):
            worker.accept(restored, "new", "https://example.org/new")

    def test_scope_tampering_expiry_and_legacy(self):
        token = self.codec.issue_page(self.scope, 2, set(), ttl=60)
        changed = ("A" if token[0] != "A" else "B") + token[1:]
        for invalid, scope in ((changed, self.scope), (token, "a" * 64),
                               (token + "=", self.scope),
                               (ProviderContinuation(b"x" * 32).issue(self.scope, 2), self.scope)):
            with self.assertRaises(InvalidContinuation):
                self.codec.resolve_page(invalid, scope)
        self.now += 60
        with self.assertRaises(InvalidContinuation):
            self.codec.resolve_page(token, self.scope)
