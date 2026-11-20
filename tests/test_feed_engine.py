import sys
import types
import unittest

sys.path.insert(0, "app/src/main/python")
# feed_bridge only needs yt_dlp when a live search is executed; these unit tests
# exercise its deterministic filtering and ranking helpers without network access.
sys.modules.setdefault("yt_dlp", types.SimpleNamespace(YoutubeDL=object))

import feed_bridge
import recommendation_engine


class ShortsFilteringTests(unittest.TestCase):
    def test_known_short_duration_is_accepted(self):
        self.assertTrue(feed_bridge._is_short_candidate({
            "url": "https://www.youtube.com/watch?v=abc", "duration": 58
        }))

    def test_long_watch_url_is_rejected(self):
        self.assertFalse(feed_bridge._is_short_candidate({
            "url": "https://www.youtube.com/watch?v=abc", "duration": 420
        }))

    def test_unknown_duration_requires_explicit_short_route(self):
        self.assertTrue(feed_bridge._is_short_candidate({
            "url": "https://www.youtube.com/shorts/abc", "duration": 0
        }))
        self.assertFalse(feed_bridge._is_short_candidate({
            "url": "https://www.youtube.com/watch?v=abc", "duration": 0
        }))

    def test_long_reel_is_rejected(self):
        self.assertFalse(feed_bridge._is_short_candidate({
            "url": "https://www.instagram.com/reel/abc/", "duration": 240
        }))



class SearchSourceTests(unittest.TestCase):
    def test_video_search_excludes_music_only_source(self):
        labels = {label for _, label, _ in feed_bridge.VIDEO_PLATFORM_SEARCHES}
        self.assertNotIn("SoundCloud", labels)

    def test_music_search_has_youtube_soundcloud_and_bandcamp(self):
        labels = {label for _, label, _ in feed_bridge.MUSIC_PLATFORM_SEARCHES}
        self.assertTrue({"YouTube", "SoundCloud", "Bandcamp"}.issubset(labels))

    def test_all_search_includes_multiple_video_sources_and_music(self):
        labels = {label for _, label, _ in feed_bridge.PLATFORM_SEARCHES}
        self.assertTrue({"YouTube", "Facebook", "Instagram", "TikTok", "SoundCloud"}.issubset(labels))


class RecommendationTests(unittest.TestCase):
    def test_not_interested_url_is_excluded(self):
        rows = [
            {"url": "https://example.com/blocked", "title": "Space documentary", "platform": "Web"},
            {"url": "https://example.com/keep", "title": "Cooking tutorial", "platform": "Web"},
        ]
        ranked = recommendation_engine.rank_candidates(
            rows, {"blocked_urls": ["https://example.com/blocked"]}
        )
        self.assertEqual([item["url"] for item in ranked], ["https://example.com/keep"])

    def test_positive_history_influences_ranking(self):
        rows = [
            {"url": "https://example.com/cooking", "title": "Cooking recipes", "platform": "Web"},
            {"url": "https://example.com/space", "title": "Space exploration documentary", "platform": "Web"},
        ]
        ranked = recommendation_engine.rank_candidates(
            rows, {"liked_titles": ["Space exploration"]}
        )
        self.assertEqual(ranked[0]["url"], "https://example.com/space")


if __name__ == "__main__":
    unittest.main()
