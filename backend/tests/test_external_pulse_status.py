import hashlib
import unittest
from unittest.mock import Mock, patch

from backend.mobster.external_pulse_status import identity, scope_id, verify


def key(provider, native_id):
    return "live_"+hashlib.sha256((provider+"\n"+native_id).encode()).hexdigest()


class ExternalPulseStatusTests(unittest.TestCase):
    def test_canonical_provider_and_scope(self):
        native="abcdefghijk"
        stream=key("youtube",native)
        self.assertEqual(identity(stream," YouTube ",native),("youtube",native))
        self.assertEqual(scope_id(stream),scope_id(stream))
        with self.assertRaises(ValueError):
            identity(stream,"youtube","ABCDEFGHIJK")
        with self.assertRaises(ValueError):
            identity(key("peertube","example.com/../x"),"peertube","example.com/../x")

    @patch.dict("os.environ",{"YOUTUBE_DATA_API_KEY":"test"})
    def test_youtube_only_public_current_live(self):
        native="abcdefghijk"
        video={"id":native,"status":{"privacyStatus":"public"},
               "snippet":{"liveBroadcastContent":"live"}}
        fetch=Mock(return_value=(200,{"items":[video]}))
        self.assertEqual(verify("youtube",native,fetch),"live")
        video["liveStreamingDetails"]={"actualEndTime":"2026-12-15"}
        self.assertEqual(verify("youtube",native,fetch),"ended")
        video["status"]["privacyStatus"]="private"
        self.assertEqual(verify("youtube",native,fetch),"unavailable")
        fetch.return_value=(302,None)
        self.assertEqual(verify("youtube",native,fetch),"unverifiable")

    @patch.dict("os.environ",{"PEERTUBE_LIVE_INSTANCE_ALLOWLIST":"video.example"})
    def test_peertube_allowlist_and_live_state(self):
        fetch=Mock(return_value=(200,{"uuid":"abcdef","privacy":{"id":1},
                                    "state":{"id":1},"isLive":True}))
        self.assertEqual(verify("peertube","other.example/abcdef",fetch),"unverifiable")
        fetch.assert_not_called()
        self.assertEqual(verify("peertube","video.example/abcdef",fetch),"live")
        fetch.assert_called_once_with("video.example","/api/v1/videos/abcdef")
        fetch.return_value=(200,{"uuid":"abcdef","privacy":{"id":1},"state":{"id":5},"isLive":True})
        self.assertEqual(verify("peertube","video.example/abcdef",fetch),"ended")
