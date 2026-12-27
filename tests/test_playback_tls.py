"""Local deterministic regression for provider TLS errors; no source site is contacted."""
import json
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")
try:
    import yt_dlp
except ModuleNotFoundError:
    sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=object)
import feed_bridge

URL = "https://example.org/public-domain-test-video"
TLS_ALERT = "[SSL: TLSV1_ALERT_INTERNAL_ERROR] tlsv1 alert internal error"
CERTIFICATE = "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"
FORMAT = {"url": "https://cdn.example.org/authorized-test.mp4", "ext": "mp4",
          "vcodec": "avc1", "acodec": "aac", "height": 360}
INFO = {"title": "Authorized fixture", "formats": [FORMAT]}

class PlaybackTlsTests(unittest.TestCase):
    def resolve(self, errors, **kwargs):
        with patch.object(feed_bridge.yt_dlp, "YoutubeDL") as factory:
            extract = factory.return_value.__enter__.return_value.extract_info
            extract.side_effect = errors
            result = json.loads(feed_bridge.resolve_playback_url(URL, **kwargs))
            return result, factory.call_args_list, extract.call_args_list

    def test_internal_alert_reconnects_identically_and_can_recover(self):
        result, options, calls = self.resolve([RuntimeError(TLS_ALERT), INFO])
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(options[0], options[1])
        self.assertFalse(options[0].args[0].get("nocheckcertificate", False))

    def test_persistent_alert_stops_and_does_not_leak_raw_source(self):
        result, options, _ = self.resolve([RuntimeError(TLS_ALERT + " " + URL)] * 2)
        self.assertEqual(len(options), 2)
        self.assertEqual(result["error_code"], "tls_handshake_failed")
        self.assertFalse(result["retryable"])
        self.assertNotIn(URL, result["error"])
        self.assertNotIn(TLS_ALERT, result["error"])

    def test_trust_failure_stops_without_retry_or_downgrade(self):
        result, options, _ = self.resolve([RuntimeError(CERTIFICATE)])
        self.assertEqual(len(options), 1)
        self.assertEqual(result["error_code"], "tls_certificate_invalid")
        self.assertFalse(result["retryable"])
        self.assertFalse(options[0].args[0].get("nocheckcertificate", False))

    def test_access_restriction_is_not_retried_even_with_tls_alert(self):
        result, options, _ = self.resolve([RuntimeError("HTTP Error 403 Forbidden " + TLS_ALERT)])
        self.assertEqual(len(options), 1)
        self.assertEqual(result["error_code"], "access_denied")
        self.assertFalse(result["retryable"])

    def test_unsupported_protocol_is_not_retried(self):
        result, options, _ = self.resolve([RuntimeError("[SSL: WRONG_VERSION_NUMBER] wrong version number")])
        self.assertEqual(len(options), 1)
        self.assertEqual(result["error_code"], "tls_handshake_failed")

    def test_normal_format_fallback_still_works(self):
        result, options, _ = self.resolve([RuntimeError("Requested format not available"), INFO])
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(options), 2)
        self.assertNotEqual(options[0].args[0]["format"], options[1].args[0]["format"])

if __name__ == "__main__":
    unittest.main()
