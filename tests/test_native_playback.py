import json
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")
try:
    import yt_dlp
except ModuleNotFoundError as error:
    if error.name != "yt_dlp":
        raise
    sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=object)

import feed_bridge


class NativePlaybackTests(unittest.TestCase):
    track = "https://soundcloud.com/creator/song"
    short = "https://video.example.test/shorts/abcdefghijk"

    def resolve(self, info, page=None, audio=True, **kwargs):
        with patch.object(feed_bridge.yt_dlp, "YoutubeDL") as factory:
            extract = factory.return_value.__enter__.return_value.extract_info
            extract.return_value = info
            payload = json.loads(feed_bridge.resolve_playback_url(
                page or self.track, audio_only=audio, **kwargs))
            self.assertTrue(payload["ok"], payload)
            extract.assert_called_once_with(page or self.track, download=False)
            return payload

    def test_signed_hls_audio_survives_without_a_file_extension(self):
        url = "https://cdn.example/playlist/stream?signature=abc"
        payload = self.resolve({"title": "Track", "formats": [{
            "url": url, "vcodec": "none", "protocol": "m3u8_native",
            "ext": "mp3", "acodec": None,
            "http_headers": {"Origin": "https://soundcloud.com", "Cookie": "session=private"},
        }]})
        self.assertEqual(payload["mode"], "audio")
        self.assertEqual(payload["url"], url)
        self.assertEqual(payload["audio_url"], url)
        self.assertEqual(payload["mime_type"], "application/x-mpegURL")
        self.assertEqual(payload["http_headers"]["Origin"], "https://soundcloud.com")
        self.assertNotIn("Cookie", payload["http_headers"])

    def test_bandcamp_file_without_codec_metadata_is_usable(self):
        url = "https://cdn.example/audio?token=1"
        payload = self.resolve({"url": url, "ext": "mp3"}, "https://artist.bandcamp.com/track/song")
        self.assertEqual(payload["audio_url"], url)
        self.assertEqual(payload["mime_type"], "")

    def test_full_public_audio_beats_preview_and_unplayable_fragments(self):
        url = "https://cdn.example/full"
        payload = self.resolve({"formats": [
            {"url": "https://cdn.example/preview", "vcodec": "none", "format_id": "http_mp3_preview", "abr": 320},
            {"url": "https://cdn.example/drm", "vcodec": "none", "has_drm": True, "abr": 300},
            {"url": "https://cdn.example/base", "vcodec": "none", "protocol": "http_dash_segments", "abr": 256},
            {"url": url, "acodec": "aac", "vcodec": "none", "abr": 128},
        ]})
        self.assertEqual(payload["audio_url"], url)

    def test_default_download_analysis_selector_recovers_format_failure_without_downloading(self):
        with patch.object(feed_bridge.yt_dlp, "YoutubeDL") as factory:
            extract = factory.return_value.__enter__.return_value.extract_info
            extract.side_effect = [RuntimeError("Requested format is not available"),
                                   {"url": "https://cdn.example/audio", "ext": "mp3"}]
            payload = json.loads(feed_bridge.resolve_playback_url(self.track, audio_only=True))
            self.assertTrue(payload["ok"])
            self.assertEqual(extract.call_count, 2)
            for call in factory.call_args_list:
                self.assertTrue(call.args[0]["skip_download"])
                self.assertIsNot(call.args[0].get("cachedir"), False)
            self.assertNotIn("format", factory.call_args_list[1].args[0])

    def test_short_can_use_separate_avc_and_audio(self):
        video = {"url": "https://cdn.example/clip", "vcodec": "avc1", "acodec": "none", "height": 720}
        audio = {"url": "https://cdn.example/sound", "vcodec": "none", "acodec": "mp4a"}
        payload = self.resolve({"requested_formats": [video, audio]}, self.short, audio=False)
        self.assertEqual(payload["mode"], "merged_tracks")
        self.assertEqual(payload["video_url"], video["url"])
        self.assertEqual(payload["audio_url"], audio["url"])

    def test_fragment_base_never_replaces_a_playable_video(self):
        url = "https://cdn.example/movie.mp4"
        payload = self.resolve({"duration": 500, "formats": [
            {"url": "https://cdn.example/base/", "protocol": "http_dash_segments", "height": 1080},
            {"url": url, "vcodec": "avc1", "acodec": "aac", "height": 720},
        ]}, "https://video.example.test/watch/abcdefghijk", audio=False)
        self.assertEqual(payload["url"], url)
        self.assertEqual(payload["mode"], "combined")

    def test_access_denial_is_terminal(self):
        for page, audio in [(self.track, True), (self.short, False)]:
            with patch.object(feed_bridge.yt_dlp, "YoutubeDL") as factory, \
                    patch.object(feed_bridge, "_piped_public_fallback") as fallback:
                extract = factory.return_value.__enter__.return_value.extract_info
                extract.side_effect = RuntimeError("HTTP Error 403: Forbidden")
                payload = json.loads(feed_bridge.resolve_playback_url(page, audio_only=audio))
                self.assertEqual(payload["error_code"], "access_denied")
                self.assertFalse(payload["retryable"])
                self.assertEqual(extract.call_count, 1)
                fallback.assert_not_called()

    def test_soundcloud_from_search_cache_with_real_extractor(self):
        # Exercise the pinned extractor and selector offline. A fresh bootstrap
        # is intentionally unavailable, as on a slow mobile connection.
        if not hasattr(feed_bridge.yt_dlp, "__version__") and not hasattr(feed_bridge.yt_dlp, "__path__"):
            self.skipTest("yt-dlp is optional for offline unit tests")
        import os
        import tempfile
        from yt_dlp.extractor.soundcloud import SoundcloudIE

        def provider(url, *args, **kwargs):
            if "/resolve?" in url:
                return {
                    "id": 1234, "title": "Example track", "duration": 195000,
                    "permalink_url": self.track, "media": {"transcodings": [{
                        "url": "https://api.example.test/stream", "preset": "aac_160k",
                        "format": {"protocol": "hls", "mime_type": 'audio/mp4; codecs="mp4a.40.2"'},
                    }]},
                }
            return {"url": "https://cdn.example.test/signed?token=test"}

        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"XDG_CACHE_HOME": temp}):
            with feed_bridge.yt_dlp.YoutubeDL({"quiet": True}) as ydl:
                ydl.cache.store("soundcloud", "client_id", "test-fixture")
            with patch.object(SoundcloudIE, "_call_api", side_effect=provider), \
                    patch.object(SoundcloudIE, "_update_client_id", side_effect=RuntimeError("Offline")) as bootstrap:
                result = json.loads(feed_bridge.resolve_playback_url(self.track, None, "{}", "", 0, True))
                bootstrap.assert_not_called()
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["audio_url"], "https://cdn.example.test/signed?token=test")
                self.assertEqual(result["mime_type"], "application/x-mpegURL")
