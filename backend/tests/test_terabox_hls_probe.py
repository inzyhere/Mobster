"""Offline coverage for the deliberately non-public HLS probe."""
import unittest
from unittest.mock import Mock, patch

from mobster.terabox_hls_probe import MAX_MANIFEST_BYTES, probe, validate_manifest

TOKEN = "private-creator-token"
SEGMENT = "https://v1.terabox.com/video/test/segment?sign=opaque"


def playlist(url=SEGMENT, extra=""):
    return ("#EXTM3U\n#EXT-X-TARGETDURATION:15\n" + extra +
            "#EXTINF:10,\n" + url + "\n#EXTINF:2.5,\n" + url +
            "\n#EXT-X-ENDLIST\n").encode()


class HlsProbeTests(unittest.TestCase):
    def test_only_sanitized_summary_returned(self):
        self.assertEqual(validate_manifest(playlist(), TOKEN),
                         dict(segmentCount=2, durationSeconds=12.5, targetDurationSeconds=15))

    def test_reject_credentials_unsafe_hosts_and_unsupported_tags(self):
        for raw in (
            playlist(SEGMENT + "&access_tokens=other"),
            playlist(SEGMENT + "&access%5Ftokens=other"),
            playlist(SEGMENT + "&sign=private%2Dcreator%2Dtoken"),
            playlist("https://evil.example/video/segment"),
            playlist("https://v1.terabox.com.evil.example/video/segment"),
            playlist("http://v1.terabox.com/video/segment"),
            playlist("https://user@v1.terabox.com/video/segment"),
            playlist("https://v1.terabox.com/video/nested.m3u8"),
            playlist("/video/segment"),
            playlist(extra='#EXT-X-KEY:METHOD=AES-128,URI="https://v1.terabox.com/key"\n'),
            playlist(extra="#EXT-X-STREAM-INF:BANDWIDTH=100\n"),
            playlist().replace(b"#EXT-X-ENDLIST", b""),
            b"x" * (MAX_MANIFEST_BYTES + 1),
        ):
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                validate_manifest(raw, TOKEN)

    def test_probe_keeps_token_server_side_and_never_fetches_segments(self):
        transfer = Mock(api="https://api.terabox.com", token=TOKEN)
        transfer.manifest.return_value = ("/creator/file.mp4", [], [], [])
        target = Mock()
        with patch("mobster.terabox_hls_probe.requests.get") as get:
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.iter_content.return_value = iter([playlist()])
            result = probe(transfer, target, "77", "video", "M3U8_AUTO_720")
            self.assertFalse(result["directDeliveryVerified"])
            self.assertNotIn(TOKEN, str(result))
            self.assertNotIn(SEGMENT, str(result))
            transfer.link.assert_called_once_with(target, "77")
            get.assert_called_once()
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            self.assertEqual(get.call_args.args[0], "https://api.terabox.com/openapi/api/streaming")

    def test_probe_denies_wrong_rendition_and_redirect(self):
        transfer = Mock(api="https://api.terabox.com", token=TOKEN)
        transfer.manifest.return_value = ("/creator/file.mp4", [], [], [])
        with patch("mobster.terabox_hls_probe.requests.get") as get:
            with self.assertRaises(ValueError):
                probe(transfer, Mock(), "77", "audio", "M3U8_AUTO_720")
            get.assert_not_called()
            get.return_value.__enter__.return_value.status_code = 302
            with self.assertRaises(ValueError):
                probe(transfer, Mock(), "77", "video", "M3U8_AUTO_720")
