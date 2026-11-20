"""Unit tests for yt-dlp extractor matching without network or yt-dlp install."""
import importlib
import sys
import types
import unittest
from unittest.mock import patch


class _FakeVimeo:
    IE_NAME = "vimeo"

    @classmethod
    def ie_key(cls):
        return "Vimeo"

    @classmethod
    def suitable(cls, url):
        return "vimeo.com/" in url


class _FakeYouTube:
    IE_NAME = "youtube"

    @classmethod
    def ie_key(cls):
        return "Youtube"

    @classmethod
    def suitable(cls, url):
        return "youtube.com/" in url


class _FakeGeneric:
    IE_NAME = "generic"

    @classmethod
    def ie_key(cls):
        return "Generic"

    @classmethod
    def suitable(cls, url):
        return True


class ExtractorLocatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fake_yt_dlp = types.ModuleType("yt_dlp")
        fake_yt_dlp.version = types.SimpleNamespace(__version__="test")
        fake_yt_dlp.YoutubeDL = object
        fake_yt_dlp.utils = types.SimpleNamespace(DownloadError=Exception)
        fake_extractors = types.ModuleType("yt_dlp.extractor")
        fake_extractors.gen_extractor_classes = lambda: [
            _FakeVimeo, _FakeYouTube, _FakeGeneric
        ]
        fake_yt_dlp.extractor = fake_extractors
        cls.modules = {
            "yt_dlp": fake_yt_dlp,
            "yt_dlp.extractor": fake_extractors,
            "requests": types.ModuleType("requests"),
        }
        with patch.dict(sys.modules, cls.modules):
            cls.bridge = importlib.import_module("ytdlp_bridge")

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("ytdlp_bridge", None)

    def test_locates_specific_site_extractor_and_excludes_generic(self):
        result = self.bridge._locate_extractor("https://vimeo.com/123456")
        self.assertEqual(result["supported_extractor_count"], 2)
        self.assertEqual(result["matched_extractor_count"], 1)
        self.assertEqual(result["primary_extractor"]["key"], "Vimeo")
        self.assertTrue(result["matched"])
        self.assertTrue(result["generic_fallback_available"])

    def test_unknown_site_uses_generic_fallback_without_false_match(self):
        result = self.bridge._locate_extractor("https://unknown.example/video")
        self.assertEqual(result["supported_extractor_count"], 2)
        self.assertEqual(result["matched_extractor_count"], 0)
        self.assertIsNone(result["primary_extractor"])
        self.assertFalse(result["matched"])
        self.assertTrue(result["generic_fallback_available"])


if __name__ == "__main__":
    unittest.main()
