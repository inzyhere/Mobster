import unittest
from unittest.mock import patch

from backend.mobster.feed_continuation import InvalidContinuation
from backend.mobster.video_provider_discovery import (
    discover_video, normalize_video, VideoProviderUnavailable, source_url,
)
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware

SECRET = b"x" * 32
ROW = {"uuid": "00000000-0000-4000-8000-000000000001",
       "url": "https://video.example.org/w/abc", "name": "Example",
       "nsfw": False, "privacy": {"id": 1}, "licence": {"id": 1},
       "isLive": False, "state": {"id": 1}}


class ProviderDiscoveryTests(unittest.TestCase):
    def setUp(self):
        enabled = patch.dict("os.environ", {"MOBSTER_VIDEO_PROVIDER_ENABLED": "true"})
        enabled.start()
        self.addCleanup(enabled.stop)

    def test_source_page_only_and_surface_eligibility(self):
        item = normalize_video(ROW, "home")
        self.assertEqual(item["playbackPolicy"], "source_page_only")
        self.assertFalse(item["licenseVerified"])
        self.assertNotIn("mediaUrl", item)
        self.assertIsNone(normalize_video(ROW, "live"))
        self.assertIsNone(normalize_video(ROW, "shorts"))
        live = dict(ROW, isLive=True, state={"id": 4})
        self.assertEqual(normalize_video(live, "live")["liveState"], "upcoming")
        self.assertIsNone(normalize_video(live, "home"))
        self.assertIsNone(normalize_video(dict(live, state={"id": 5}), "live"))
        self.assertIsNone(normalize_video(dict(live, state=None), "live"))

    def test_unsafe_and_unlicensed_rows(self):
        for change in ({"nsfw": True}, {"nsfw": None}, {"privacy": {"id": 2}},
                       {"licence": {"id": 4}}, {"url": "http://video.example.org/a"},
                       {"url": "https://127.0.0.1/a"}, {"url": "https://host.internal/a"}):
            self.assertIsNone(normalize_video(dict(ROW, **change), "home"))
        self.assertIsNone(source_url("https://user@video.example.org/a"))
        self.assertIsNone(source_url("https://video.example.org:8443/a"))

    def test_continuation_is_session_and_account_bound(self):
        def fetch(q, page):
            self.assertEqual(q, "music")
            return {"data": [ROW, ROW], "total": 40}
        one = discover_video(SECRET, "a", surface="home", term=" Music ", fetch=fetch)
        self.assertEqual(len(one["items"]), 1)
        args = dict(surface="home", term="music", session=one["feedSessionId"],
                    cursor=one["nextCursor"], fetch=fetch)
        two = discover_video(SECRET, "a", **args)
        self.assertFalse(two["hasMore"])
        self.assertEqual(two["items"], [])
        for change in ({"surface": "live"}, {"term": "other"},
                       {"session": "00000000-0000-4000-8000-000000000002"}):
            with self.assertRaises(InvalidContinuation):
                discover_video(SECRET, "a", **dict(args, **change))
        with self.assertRaises(InvalidContinuation):
            discover_video(SECRET, "b", **args)

    def test_filtered_empty_page_can_continue(self):
        result = discover_video(SECRET, None, surface="live", term="news",
                                fetch=lambda q, p: {"data": [ROW], "total": 100})
        self.assertEqual(result["items"], [])
        self.assertTrue(result["hasMore"])

    def test_disabled_route_and_rate_policy(self):
        with patch.dict("os.environ", {"MOBSTER_VIDEO_PROVIDER_ENABLED": "false"}):
            with self.assertRaises(VideoProviderUnavailable):
                discover_video(SECRET, None, surface="home", term="news",
                               fetch=lambda *_: self.fail("unexpected upstream call"))
        self.assertEqual(DatabaseRateLimitMiddleware._policy("/feed/providers/peertube", "GET"),
                         ("video-provider", 6, 60))

    def test_cross_page_dedup_does_not_refetch(self):
        different = dict(ROW, uuid="00000000-0000-4000-8000-000000000002",
                         url="https://video.example.org/w/def")
        same_url = dict(ROW, uuid="00000000-0000-4000-8000-000000000003")
        calls = []
        def fetch(q, page):
            calls.append(page)
            return {"data": [ROW] if page == 1 else [ROW, same_url, different], "total": 40}
        one = discover_video(SECRET, None, surface="home", term="news", fetch=fetch)
        two = discover_video(SECRET, None, surface="home", term="news", fetch=fetch,
                             cursor=one["nextCursor"], session=one["feedSessionId"])
        self.assertEqual([x["id"] for x in two["items"]], ["peertube:" + different["uuid"]])
        self.assertEqual(calls, [1, 2])
