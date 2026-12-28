from unittest import TestCase
from unittest.mock import MagicMock, patch
from backend.mobster.video_thumbnail_relay import (
    VideoThumbnailRelay, RELAY_SOURCE_LIMIT, RELAY_REQUESTED_SOURCE_LIMIT,
    relay_capacity_available)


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
    @patch("backend.mobster.video_thumbnail_relay.relay_capacity_available", return_value=True)
    @patch("backend.mobster.video_thumbnail_relay.process_one", return_value=True)
    def test_one_bounded_attempt(self, process, capacity, _):
        self.relay._drain()
        process.assert_called_once_with(self.connect.return_value.__enter__.return_value,
                                        self.storage, source_limit=RELAY_SOURCE_LIMIT)
        self.assertFalse(self.relay._running)

    @patch("backend.mobster.video_thumbnail_relay.shutil.which", return_value="/usr/bin/ffmpeg")
    @patch("backend.mobster.video_thumbnail_relay.relay_capacity_available", return_value=True)
    @patch("backend.mobster.video_thumbnail_relay.process_one", return_value=True)
    def test_large_request_checks_exact_asset_and_owner_and_sets_cooldown(self, process, capacity, _):
        asset = "22222222-2222-4222-8222-222222222222"
        owner = "11111111-1111-4111-8111-111111111111"
        self.relay._drain((asset, owner))
        process.assert_called_once_with(self.connect.return_value.__enter__.return_value,
            self.storage, source_limit=RELAY_REQUESTED_SOURCE_LIMIT,
            preferred_asset=asset, preferred_owner=owner)
        self.assertGreater(self.relay._next_requested, self.relay._next)

    @patch("backend.mobster.video_thumbnail_relay.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_large_hint_requires_internal_authenticated_asset_match(self, _):
        asset = "22222222-2222-4222-8222-222222222222"
        owner = "11111111-1111-4111-8111-111111111111"
        request = {"PATH_INFO": "/v1/community/assets/"+asset, "REQUEST_METHOD":"POST",
                   "QUERY_STRING":"thumbnail=1", "HTTP_AUTHORIZATION":"Bearer test"}
        self.relay.wake = MagicMock()
        def app(env, start):
            start("200 OK", [])
            return [b"result"]
        list(self.relay.wrap(app)(request, MagicMock()))
        self.relay.wake.assert_called_once_with()
        self.relay.wake.reset_mock()
        request["mobster.requested_video_poster"] = (asset,owner)
        list(self.relay.wrap(app)(request, MagicMock()))
        self.relay.wake.assert_called_once_with((asset,owner))

    @patch("backend.mobster.video_thumbnail_relay.shutil.which", return_value="/usr/bin/ffmpeg")
    @patch("backend.mobster.video_thumbnail_relay.relay_capacity_available", return_value=False)
    def test_low_capacity_does_not_open_job_connection(self, capacity, _):
        self.relay._drain()
        self.connect.assert_not_called()

    @patch("backend.mobster.video_thumbnail_relay.shutil.disk_usage")
    @patch("backend.mobster.video_thumbnail_relay.Path.read_text")
    def test_memory_and_temp_disk_bounds(self, read, disk):
        disk.return_value.free = 64 * 1024**2
        read.side_effect = ["536870912", "316723200"]
        self.assertTrue(relay_capacity_available())
        read.side_effect = ["536870912", "400000000"]
        self.assertFalse(relay_capacity_available())
        read.side_effect = ["max", OSError("not available")]
        self.assertFalse(relay_capacity_available())
        disk.return_value.free = 1
        read.side_effect = ["536870912", "100000000"]
        self.assertFalse(relay_capacity_available())
