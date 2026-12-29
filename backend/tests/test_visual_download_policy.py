"""Fast contract checks; actual SQL/relationship cases live in the PostgreSQL suite."""
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from backend.mobster.asset_download_service import create_published_owner_download, visual_download_policy


class DownloadGrantTests(unittest.TestCase):
    def setUp(self):
        self.viewer, self.asset = str(uuid4()), str(uuid4())
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.cur.fetchall.side_effect=lambda: [(self.viewer,)] if "FOR SHARE OF a" in self.cur.execute.call_args.args[0] else [(self.asset,)]

    def test_unavailable_does_not_issue_delivery(self):
        self.cur.fetchone.return_value = None
        with patch("backend.mobster.creator_assets.resolve_asset") as grant:
            with self.assertRaises(PermissionError):
                create_published_owner_download(self.conn, None, self.viewer, self.asset)
            grant.assert_not_called()
        sql, params = self.cur.execute.call_args.args
        self.assertIn("mobster_audience", sql)
        self.assertIn("visibility = 'public'", sql)
        self.assertIn("object_sha256=u.verified_sha256", sql)
        self.assertIn("d.rights_basis='public_domain'", sql)
        self.assertIn("d.review_state='accepted'", sql)
        self.assertIn("c.media_type IN ('image','video')", sql)
        self.assertEqual(params, (self.asset, self.viewer, self.viewer))

    def test_authorized_bytes_must_have_immutable_identity(self):
        self.cur.fetchone.return_value = ("video.mp4", "video/mp4", "a"*63, 20)
        with patch("backend.mobster.creator_assets.resolve_asset") as grant:
            with self.assertRaises(PermissionError):
                create_published_owner_download(self.conn, None, self.viewer, self.asset)
            grant.assert_not_called()

    def test_delivery_for_actual_viewer(self):
        self.cur.fetchone.return_value = ("video.mp4", "video/mp4", "a"*64, 20)
        with patch("backend.mobster.creator_assets.resolve_asset", return_value={
            "mimeType": "video/mp4", "url": "https://media.example/video", "expiresInSeconds": 300
        }) as grant:
            result = create_published_owner_download(self.conn, None, self.viewer, self.asset)
        grant.assert_called_once_with(self.conn, self.viewer, self.asset, None)
        self.assertEqual(result["sizeBytes"], 20)
        self.assertEqual(result["sha256"], "a"*64)

    def test_private_or_draining_asset_cannot_issue_download(self):
        self.cur.fetchone.return_value = ("video.mp4", "video/mp4", "a"*64, 20)
        self.cur.fetchall.side_effect=[[(self.viewer,)],[]]
        with patch("backend.mobster.creator_assets.resolve_asset") as grant:
            with self.assertRaises(PermissionError):
                create_published_owner_download(self.conn, None, self.viewer, self.asset)
            grant.assert_not_called()

    def test_opt_in_requires_attestation(self):
        for payload in ({"enabled":True}, {"enabled":True,"attested":False}, {"enabled":1,"attested":True}):
            with self.assertRaises(ValueError):
                visual_download_policy(self.conn, self.viewer, self.asset, payload)
        self.cur.execute.assert_not_called()

    def test_opt_in_is_hash_bound_and_revocable(self):
        self.cur.fetchone.return_value = ("b"*64, False, False)
        result = visual_download_policy(self.conn, self.viewer, self.asset, {"enabled":True,"attested":True})
        sql, params = self.cur.execute.call_args.args
        self.assertIn("INSERT INTO mobster_visual_download_permission", sql)
        self.assertEqual(params, (self.asset,self.viewer,"b"*64))
        self.assertTrue(result["enabled"])
        result = visual_download_policy(self.conn, self.viewer, self.asset, {"enabled":False})
        self.assertFalse(result["enabled"])
        self.assertIn("DELETE FROM mobster_visual_download_permission", self.cur.execute.call_args.args[0])
