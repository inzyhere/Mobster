from unittest import TestCase
from unittest.mock import MagicMock, patch
from backend.mobster.video_thumbnail_relay import VideoThumbnailRelay
from backend.mobster.video_thumbnail import DEFAULT_SOURCE_LIMIT


class VideoThumbnailRelayTests(TestCase):
    def setUp(self):
        self.storage = MagicMock(PROVIDER="neon_object_storage")
        self.connect = MagicMock()
        self.relay = VideoThumbnailRelay(self.connect, self.storage,
            env={"MOBSTER_ENABLE_VIDEO_THUMBNAIL_RELAY": "true"})

    @patch("backend.mobster.video_thumbnail_relay.shutil.which", return_value=None)
    def test_missing_ffmpeg_does_not_start(self, _):
        self.relay.wake()
        self.assertFalse(self.relay._running)
        self.connect.assert_not_called()

    @patch("backend.mobster.video_thumbnail_relay.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_opt_in_and_authorized_completed_request(self, _):
        request = {"PATH_INFO": "/v1/community/media/example", "REQUEST_METHOD": "POST",
                   "QUERY_STRING": "thumbnail=1", "HTTP_AUTHORIZATION": "Bearer test"}
        self.relay.wake = MagicMock()
        for status in ("403 Forbidden", "200 OK"):
            def app(env, start):
                start(status, [])
                return [b"result"]
            response = self.relay.wrap(app)(request, MagicMock())
            self.relay.wake.assert_not_called()
            list(response)
        self.relay.wake.assert_called_once()

    @patch("backend.mobster.video_thumbnail_relay.shutil.which", return_value="/usr/bin/ffmpeg")
    @patch("backend.mobster.video_thumbnail_relay.process_one", return_value=True)
    def test_one_bounded_attempt(self, process, _):
        self.relay._drain()
        process.assert_called_once_with(self.connect.return_value.__enter__.return_value,
                                        self.storage, source_limit=DEFAULT_SOURCE_LIMIT)
        self.assertFalse(self.relay._running)
