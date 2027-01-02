import unittest
from unittest.mock import Mock, patch

from backend.mobster.public_topic_cache import (
    KEY, MAX_BYTES, TTL_SECONDS, PublicTopicCache, configured_public_topic_cache,
)


def topics(label="Gaming"):
    return {"items": [{"topicId": "11111111-1111-4111-8111-111111111111",
                       "label": label, "canonicalKeyword": "gaming"}]}


class PublicTopicCacheTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.get.return_value = None
        self.now = 1000
        self.cache = PublicTopicCache(self.client, b"x" * 32, clock=lambda: self.now)

    def test_cache_round_trip_and_expiry(self):
        self.assertIsNone(self.cache.read())
        self.cache.write(topics("गेमिंग"))
        key, body = self.client.set.call_args.args
        self.assertEqual(key, KEY)
        self.assertEqual(self.client.set.call_args.kwargs, {"ex": TTL_SECONDS})
        self.assertLess(len(body), MAX_BYTES)
        self.client.get.return_value = body
        self.assertEqual(self.cache.read(), topics("गेमिंग"))
        self.now += TTL_SECONDS
        self.assertIsNone(self.cache.read())
        self.assertEqual(self.cache.counters(), {
            "hit": 1, "miss": 1, "rejected": 1, "unavailable": 0, "write": 1})

    def test_tampering_and_other_instance_secret(self):
        self.cache.write(topics())
        body = self.client.set.call_args.args[1]
        self.client.get.return_value = body[:-1] + bytes([body[-1] ^ 1])
        self.assertIsNone(self.cache.read())
        self.client.get.return_value = body
        other = PublicTopicCache(self.client, b"y" * 32, clock=lambda: self.now)
        self.assertIsNone(other.read())

    def test_unexpected_private_fields_or_large_results_are_not_cached(self):
        private = topics()
        private["items"][0]["accountId"] = "private"
        self.cache.write(private)
        self.cache.write({"items": topics()["items"] * 101})
        self.cache.write(topics("X" * 513))
        self.cache.write({"items": [], "signedUrl": "secret"})
        self.client.set.assert_not_called()
        self.client.get.return_value = b"x" * (MAX_BYTES + 1)
        self.assertIsNone(self.cache.read())

    def test_unavailable_fast_fallback_and_circuit_no_second_network_attempt(self):
        self.client.get.side_effect = TimeoutError("fixture")
        self.assertIsNone(self.cache.read())
        self.assertIsNone(self.cache.read())
        self.cache.write(topics())
        self.client.get.assert_called_once_with(KEY)
        self.client.set.assert_not_called()
        self.assertEqual(self.cache.counters()["unavailable"], 3)

    def test_disabled_does_not_open_secret_or_client(self):
        with patch("builtins.open", side_effect=AssertionError("not needed")):
            self.assertIsNone(configured_public_topic_cache({}, b"x"*32))
            self.assertIsNone(configured_public_topic_cache(
                {"MOBSTER_PUBLIC_TOPIC_CACHE_ENABLED": "false"}, b"x"*32))
