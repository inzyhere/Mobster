import json
import tempfile
import unittest
from unittest.mock import patch

from backend.mobster.upload_safety_adapters import FFprobeMetadataExtractor
from backend.mobster.upload_outbox_worker import UploadOutboxWorker, InvalidScanEvidence


class VerifiedShortMetadataTest(unittest.TestCase):
    def test_portrait_video_is_short_only_within_three_minutes(self):
        for duration in (12_000, 56_000, 180_000):
            self.assertTrue(UploadOutboxWorker._metadata_short(
                {"width": 1080, "height": 1920}, duration))
        self.assertFalse(UploadOutboxWorker._metadata_short(
            {"width": 1080, "height": 1920}, 180_001))
        self.assertFalse(UploadOutboxWorker._metadata_short(
            {"width": 1920, "height": 1080}, 56_000))

    def test_absent_dimensions_remain_unknown_and_invalid_rejected(self):
        self.assertIsNone(UploadOutboxWorker._metadata_short({}, 12_000))
        with self.assertRaises(InvalidScanEvidence):
            UploadOutboxWorker._metadata_short({"width": True, "height": 1920}, 12_000)
        with self.assertRaises(InvalidScanEvidence):
            UploadOutboxWorker._metadata_short({"width": 1080}, 12_000)

    def test_rotated_video_display_shape_and_album_art_are_handled(self):
        expected_hash = "a" * 64
        metadata = {"format": {"duration": "56.0"}, "streams": [
            {"codec_type": "video", "width": 200, "height": 200,
             "disposition": {"attached_pic": 1}},
            {"codec_type": "video", "width": 1920, "height": 1080,
             "side_data_list": [{"rotation": -90}]},
        ]}
        with tempfile.NamedTemporaryFile() as local, \
                patch("backend.mobster.upload_safety_adapters.shutil.which", return_value="ffprobe"), \
                patch("backend.mobster.upload_safety_adapters._download_verified",
                      return_value=(local.name + ".sample", expected_hash, 1)), \
                patch("backend.mobster.upload_safety_adapters.subprocess.run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = json.dumps(metadata)
            result = FFprobeMetadataExtractor().extract(
                storage=object(), object_key="verified", expected_sha256=expected_hash,
                mime_type="video/mp4")
        self.assertEqual(result, {"sha256": expected_hash, "durationMs": 56_000,
                                  "width": 1080, "height": 1920})
        self.assertTrue(UploadOutboxWorker._metadata_short(result, result["durationMs"]))
