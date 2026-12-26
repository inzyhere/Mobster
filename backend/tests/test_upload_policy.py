import unittest
from unittest.mock import Mock, patch

from mobster.upload_policy import processing_limit, platform_remaining, platform_upload_policy
from mobster.upload_service import UploadStorageUnavailable


class UploadPolicyTests(unittest.TestCase):
    OWNER = "00000000-0000-0000-0000-000000000001"

    def test_default_and_invalid_configuration(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(processing_limit(), 1024**3)
        for configured, expected in ((100, 100), (1024**3, 1024**3), (5*1024**3, 1024**3)):
            with patch.dict("os.environ", {"MOBSTER_IMMEDIATE_PROCESSING_LIMIT_BYTES": str(configured)}):
                self.assertEqual(processing_limit(), expected)
        for value in ("0", "-1", "bad", str(6*1024**3)):
            with patch.dict("os.environ", {"MOBSTER_IMMEDIATE_PROCESSING_LIMIT_BYTES": value}):
                self.assertEqual(processing_limit(), 0)

    def test_remaining_is_smallest_reservation_budget(self):
        cur = Mock()
        cur.fetchone.return_value = (200, 950)
        with patch("mobster.upload_policy.quota_limits", return_value=(500, 1000)):
            self.assertEqual(platform_remaining(cur, self.OWNER), 50)
        self.assertEqual(cur.execute.call_args.args[1], (self.OWNER,))

    def test_missing_storage_blocks_upload(self):
        db = Mock()
        with patch("mobster.direct_publication.direct_storage_ready",
                   side_effect=UploadStorageUnavailable("unavailable")):
            result = platform_upload_policy(db, self.OWNER, Mock(), 1000)
        self.assertFalse(result["uploadAvailable"])
        self.assertEqual(result["maxUploadBytes"], 0)
        db.cursor.assert_not_called()

    def test_policy_uses_smallest_limit_and_never_claims_cloud_capacity(self):
        from unittest.mock import MagicMock
        db = MagicMock()
        with patch("mobster.direct_publication.direct_storage_ready"), \
             patch("mobster.upload_policy.processing_limit", return_value=1000), \
             patch("mobster.upload_policy.platform_remaining", return_value=800):
            result = platform_upload_policy(db, self.OWNER, Mock(), 700)
        self.assertEqual(result["maxUploadBytes"], 700)
        self.assertTrue(result["uploadAvailable"])
        self.assertFalse(result["verificationAvailable"])
        self.assertTrue(result["directPublication"])
        self.assertFalse(result["creatorCloudUploadAvailable"])
        self.assertIsNone(result["providerFreeCapacityBytes"])
