"""Regression tests for the distinct native audio attachment grant."""
import unittest
from unittest.mock import MagicMock

from backend.mobster.media_delivery import NeonMediaDeliveryAdapter
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware

ASSET = "11111111-1111-4111-8111-111111111111"
OWNER = "22222222-2222-4222-8222-222222222222"
HASH = "a" * 64
KEY = "private/fluxhub/immutable/" + ASSET + "/" + HASH
VERSION = "sha256:" + HASH + ":etag:timestamp"


class MusicDownloadTests(unittest.TestCase):
    def setUp(self):
        self.storage = MagicMock()
        self.storage.get_object_version.return_value = VERSION
        self.storage.create_download_url.return_value = ("https://storage.example/attachment", 300)
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = (KEY, VERSION, HASH, "audio/mpeg", "audio")
        self.cursor.fetchall.side_effect=lambda: [(OWNER,)] if "FOR SHARE OF a" in self.cursor.execute.call_args.args[0] else [(ASSET,)]
        self.adapter = NeonMediaDeliveryAdapter(self.storage)

    def test_owner_attachment_not_playback(self):
        result = self.adapter.resolve_music_download(self.connection, ASSET, OWNER)
        self.assertEqual(result["contentId"], ASSET)
        self.assertEqual(result["sha256"], HASH)
        sql, params = self.cursor.execute.call_args_list[0].args
        self.assertIn("AND c.creator_account_id = %s::uuid", sql)
        self.assertEqual(params[-1], OWNER)
        self.assertEqual(sql.count("%s"), len(params))
        self.storage.create_download_url.assert_called_once_with(
            KEY, ASSET + ".mp3", "audio/mpeg", expires_in=300)
        self.storage.create_media_url.assert_not_called()

    def test_private_download_denied(self):
        self.cursor.fetchall.side_effect=[[(OWNER,)],[]]
        self.assertIsNone(self.adapter.resolve_music_download(self.connection, ASSET, OWNER))
        self.storage.create_download_url.assert_not_called()

    def test_guest_denied_before_lookup(self):
        self.assertIsNone(self.adapter.resolve_music_download(self.connection, ASSET, None))
        self.connection.cursor.assert_not_called()

    def test_no_eligible_owner_row(self):
        self.cursor.fetchone.return_value = None
        self.assertIsNone(self.adapter.resolve_music_download(self.connection, ASSET, OWNER))
        self.storage.create_download_url.assert_not_called()

    def test_changed_object_denied(self):
        self.storage.get_object_version.return_value = "different"
        self.assertIsNone(self.adapter.resolve_music_download(self.connection, ASSET, OWNER))
        self.storage.create_download_url.assert_not_called()

    def test_unsafe_url_denied(self):
        self.storage.create_download_url.return_value = ("http://storage.example/file", 300)
        self.assertIsNone(self.adapter.resolve_music_download(self.connection, ASSET, OWNER))

    def test_dedicated_rate_scope(self):
        self.assertEqual(DatabaseRateLimitMiddleware._policy(
            "/music/tracks/" + ASSET + "/download", "GET"), ("music-download", 15, 60))


if __name__ == "__main__":
    unittest.main()
