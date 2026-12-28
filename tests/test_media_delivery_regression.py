"""Offline regressions for public media delivery and explicit provider restrictions."""
import json
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")
try:
    import yt_dlp
except ModuleNotFoundError:
    sys.modules["yt_dlp"] = types.SimpleNamespace(
        YoutubeDL=object, version=types.SimpleNamespace(__version__="offline-test"))
sys.modules.setdefault("requests", types.SimpleNamespace())
import feed_bridge
import ytdlp_bridge


class FakeResolver:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def extract_info(self, *_args, **_kwargs):
        if self.error:
            raise RuntimeError(self.error)
        return self.response


class MediaDeliveryRegressionTests(unittest.TestCase):
    def test_unproven_redirect_to_html_not_playable(self):
        response = {"url": "https://example.test/project.git", "formats": []}
        with patch.object(feed_bridge.yt_dlp, "YoutubeDL", return_value=FakeResolver(response)):
            result = json.loads(feed_bridge.resolve_playback_url("https://example.test/video"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "compatible_stream_unavailable")

    def test_public_media_with_confirmed_codecs_remains_playable(self):
        response = {"url": "https://example.test/video.mp4", "vcodec": "h264", "acodec": "aac"}
        with patch.object(feed_bridge.yt_dlp, "YoutubeDL", return_value=FakeResolver(response)):
            result = json.loads(feed_bridge.resolve_playback_url("https://example.test/video"))
        self.assertTrue(result["ok"])
        self.assertEqual(result["url"], response["url"])

    def test_verification_is_terminal_for_straight_and_curly_apostrophes(self):
        for challenge in ("Sign in to confirm you're not a bot", "Sign in to confirm you’re not a bot",
                          "Automated queries", "Proof of Origin token required"):
            with self.subTest(challenge=challenge):
                with patch.object(feed_bridge.yt_dlp, "YoutubeDL", return_value=FakeResolver(
                        error=challenge + " (requested format is not available)")) as extractor, \
                     patch.object(feed_bridge, "_piped_public_fallback") as fallback:
                    result = json.loads(feed_bridge.resolve_playback_url("https://video.example.test/watch/abcdefghijk"))
                self.assertFalse(result["ok"])
                self.assertEqual(result["error_code"], "provider_verification_required")
                self.assertFalse(result["retryable"])
                extractor.assert_called_once()
                fallback.assert_not_called()

    def test_empty_download_formats_are_failure_not_success(self):
        # A sibling offline test may have installed a minimal yt_dlp stub.
        with patch.object(ytdlp_bridge.yt_dlp, "version", types.SimpleNamespace(__version__="offline-test"), create=True), \
             patch.object(ytdlp_bridge, "YoutubeDL", return_value=FakeResolver({"formats": []})), \
             patch.object(ytdlp_bridge, "_locate_extractor", return_value={}), \
             patch.object(ytdlp_bridge, "_probe_direct_media", return_value=None):
            result = json.loads(ytdlp_bridge.analyze("https://video.example.test/watch/abcdefghijk"))
        self.assertFalse(result["ok"])
        self.assertIn("downloadable", result["error"])
