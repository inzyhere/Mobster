import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock
from backend.mobster.creator_assets import set_avatar, resolve_asset, list_assets

OWNER = "11111111-1111-4111-8111-111111111111"
CREATOR = "22222222-2222-4222-8222-222222222222"
ASSET = "33333333-3333-4333-8333-333333333333"

class CreatorAssetsTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value

    def test_avatar_owner_size_and_approval(self):
        self.cur.fetchone.return_value = (ASSET,)
        self.assertEqual(set_avatar(self.conn, OWNER, {"assetId":ASSET})["avatarAssetId"], ASSET)
        sql, args = self.cur.execute.call_args_list[0].args
        self.assertIn("creator_account_id = %s", sql)
        self.assertIn("524288", sql)
        self.assertIn("moderation_state = 'approved'", sql)
        self.assertEqual(args, (ASSET, OWNER))

    def test_ineligible_avatar_rejected(self):
        self.cur.fetchone.return_value = None
        with self.assertRaises(ValueError):
            set_avatar(self.conn, OWNER, {"assetId":ASSET})
        self.assertEqual(self.cur.execute.call_count, 1)

    def test_remove_avatar_does_not_delete_media(self):
        set_avatar(self.conn, OWNER, {"assetId":None})
        self.assertIn("DELETE FROM mobster_profile_avatar", self.cur.execute.call_args.args[0])

    def test_blocked_media_never_gets_grant(self):
        self.cur.fetchone.return_value = None
        delivery = MagicMock()
        self.assertIsNone(resolve_asset(self.conn, OWNER, ASSET, delivery))
        delivery.resolve_published_asset.assert_not_called()

    def test_exact_asset_grant(self):
        self.cur.fetchone.return_value = ("video","video/mp4")
        delivery = MagicMock()
        delivery.resolve_published_asset.return_value = "https://media.example/file"
        self.assertEqual(resolve_asset(self.conn, OWNER, ASSET, delivery)["assetId"], ASSET)
        delivery.resolve_published_asset.assert_called_once_with(
            self.conn, ASSET, purpose="media", expires_in_seconds=300,
            feed_item={"sourceType":"catalogue_asset","contentId":ASSET,"mediaType":"video"}, account_id=OWNER)

    def test_creator_catalogue_filters(self):
        self.cur.fetchone.return_value = (CREATOR,"member","Member","",False)
        self.cur.fetchall.return_value = []
        list_assets(self.conn, OWNER, CREATOR)
        sql, args = self.cur.execute.call_args.args
        self.assertIn("account_block",sql)
        self.assertIn("c.source_type = 'catalogue_asset'",sql)
        self.assertEqual(args,[CREATOR,OWNER,OWNER,21])

    def test_public_creator_video_preserves_server_short_classification(self):
        self.cur.fetchone.return_value = (CREATOR,"member","Member","",False)
        self.cur.fetchall.return_value = [(ASSET,"Clip","video",datetime.now(timezone.utc),21154,True)]
        row=list_assets(self.conn, OWNER, CREATOR)["items"][0]
        self.assertTrue(row["isShort"])
        self.assertEqual(row["durationMs"],21154)
