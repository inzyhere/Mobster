import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.media_delivery import NeonMediaDeliveryAdapter

ASSET="11111111-1111-4111-8111-111111111111"
OWNER="22222222-2222-4222-8222-222222222222"

class MusicDownloadEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.storage=MagicMock()
        self.connection=MagicMock()
        self.cur=self.connection.cursor.return_value.__enter__.return_value
        self.cur.fetchall.return_value=[(ASSET,)]
        self.delivery=NeonMediaDeliveryAdapter(self.storage)

    def test_guest_has_no_capability(self):
        self.assertEqual(self.delivery.music_download_eligible_ids(self.connection,[ASSET],None),set())
        self.connection.cursor.assert_not_called()

    def test_owner_only_does_not_reference_new_table(self):
        with patch("backend.mobster.media_delivery.listener_downloads_enabled",return_value=False):
            self.assertEqual(self.delivery.music_download_eligible_ids(self.connection,[ASSET,ASSET],OWNER),{ASSET})
        sql, params=self.cur.execute.call_args.args
        self.assertNotIn("music_offline_permission",sql)
        self.assertEqual(params[1],[ASSET])
        self.assertEqual(sql.count("%s"),len(params))
        self.storage.create_download_url.assert_not_called()
        self.storage.get_object_version.assert_not_called()

    def test_enabled_uses_current_review_and_hash(self):
        with patch("backend.mobster.media_delivery.listener_downloads_enabled",return_value=True):
            self.delivery.music_download_eligible_ids(self.connection,[ASSET],OWNER)
        sql, params=self.cur.execute.call_args.args
        self.assertIn("p.state = 'approved'",sql)
        self.assertIn("p.object_sha256 = u.verified_sha256",sql)
        self.assertIn("newer.declaration_version",sql)
        self.assertEqual(sql.count("%s"),len(params))
