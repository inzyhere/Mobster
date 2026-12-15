import unittest
from unittest.mock import patch
from urllib.parse import urlencode
import json

from backend.mobster.feed_continuation import InvalidContinuation
from backend.mobster.provider_gateway import discover_provider, UnsupportedProviderSurface
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware
from backend.mobster.http_api import FeedHttpApi

SECRET = b"x" * 32
TRACK = {"id": "00000000-0000-4000-8000-000000000001",
         "title": "Example", "creator": "Artist",
         "sourcePage": "https://audio.example.org/track", "license": "by",
         "licenseUrl": "https://creativecommons.org/licenses/by/4.0/",
         "durationMs": 1000}


class ProviderGatewayTests(unittest.TestCase):
    @patch("backend.mobster.provider_gateway.search_open_music")
    def test_music_scope_and_contract(self, search):
        search.side_effect = lambda q, p: {"items": [TRACK, TRACK],
                                           "nextPage": 2 if p == 1 else None}
        first = discover_provider("openverse", SECRET, "a", surface="music", term=" Test ")
        self.assertEqual(len(first["items"]), 1)
        self.assertEqual(first["items"][0]["id"], "openverse:" + TRACK["id"])
        self.assertFalse(first["items"][0]["licenseVerified"])
        self.assertEqual(first["items"][0]["playbackPolicy"], "source_page_only")
        self.assertNotIn("mediaUrl", first["items"][0])
        args = dict(surface="music", term="test", session=first["feedSessionId"], cursor=first["nextCursor"])
        second = discover_provider("openverse", SECRET, "a", **args)
        self.assertFalse(second["hasMore"])
        self.assertEqual(second["items"], [])
        for owner, changes in (("b", {}), ("a", {"term": "different"}),
                               ("a", {"session": "00000000-0000-4000-8000-000000000003"})):
            with self.assertRaises(InvalidContinuation):
                discover_provider("openverse", SECRET, owner, **dict(args, **changes))
        self.assertEqual(search.call_count, 2)

    @patch("backend.mobster.provider_gateway.search_open_music")
    def test_unsupported_surface_does_not_call_provider(self, search):
        with self.assertRaises(UnsupportedProviderSurface):
            discover_provider("openverse", SECRET, None, surface="shorts", term="test")
        search.assert_not_called()

    def test_aliases_share_all_quota_buckets_and_fail_closed(self):
        middleware = DatabaseRateLimitMiddleware(lambda *_: [b"ok"], lambda: None, SECRET)
        calls = []
        middleware._consume_many = lambda buckets: (calls.append(tuple(buckets)) or (True, 1))
        for path in ("/music/discover/openverse", "/feed/providers/openverse"):
            self.assertEqual(middleware({"PATH_INFO": path, "REQUEST_METHOD": "GET"}, lambda *_: None), [b"ok"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(len(calls[0]), 3)
        self.assertEqual([(limit, window) for _, limit, window in calls[0]],
                         [(6, 60), (3, 60), (60, 86400)])
        self.assertEqual(len({key for key, _, _ in calls[0]}), 3)
        def unavailable(*args):
            raise RuntimeError("db unavailable")
        middleware._consume_many = unavailable
        statuses = []
        middleware({"PATH_INFO": "/feed/providers/openverse", "REQUEST_METHOD": "GET"},
                   lambda status, headers: statuses.append(status))
        self.assertEqual(statuses, ["503 Service Unavailable"])

    @patch("backend.mobster.provider_gateway.search_open_music")
    def test_http_dispatch(self, search):
        search.return_value = {"items": [TRACK], "nextPage": None}
        api = FeedHttpApi(lambda: self.fail("unexpected repository access"), SECRET, lambda _: None)
        def call(query, method="GET"):
            statuses = []
            body = api({"PATH_INFO": "/feed/providers/openverse", "REQUEST_METHOD": method,
                        "QUERY_STRING": urlencode(query)}, lambda status, headers: statuses.append(status))
            return statuses[0], json.loads(b"".join(body))
        status, payload = call({"q": "test"})
        self.assertEqual(status, "200 OK")
        self.assertEqual(payload["provider"], "openverse")
        self.assertTrue(call({"q": "test", "surface": "shorts"})[0].startswith("422"))
        self.assertTrue(call({"q": "test"}, "POST")[0].startswith("405"))
        self.assertTrue(call({"q": "test", "cursor": "bad"})[0].startswith("400"))
        self.assertEqual(search.call_count, 1)

    @patch("backend.mobster.provider_gateway.search_open_music")
    def test_cross_page_source_and_identity_dedup_and_distinct_query(self, search):
        one = dict(TRACK, sourcePage="https://audio.example.org/track?id=1")
        same_url = dict(one, id="00000000-0000-4000-8000-000000000002")
        same_id = dict(one, sourcePage="https://audio.example.org/other")
        different = dict(one, id="00000000-0000-4000-8000-000000000003",
                         sourcePage="https://audio.example.org/track?id=2")
        search.side_effect = [{"items": [one], "nextPage": 2},
                              {"items": [same_url, same_id], "nextPage": 3},
                              {"items": [one, different], "nextPage": None}]
        first = discover_provider("openverse", SECRET, None, surface="music", term="test")
        args = dict(surface="music", term="test", session=first["feedSessionId"])
        second = discover_provider("openverse", SECRET, None, cursor=first["nextCursor"], **args)
        self.assertEqual(second["items"], [])
        self.assertTrue(second["hasMore"])
        third = discover_provider("openverse", SECRET, None, cursor=second["nextCursor"], **args)
        self.assertEqual([x["sourcePage"] for x in third["items"]], [different["sourcePage"]])
        self.assertFalse(third["hasMore"])
        self.assertEqual(search.call_count, 3)
