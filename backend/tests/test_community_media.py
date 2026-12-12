import unittest
from unittest.mock import MagicMock
from backend.mobster.community_service import resolve_post_media

OWNER = "11111111-1111-4111-8111-111111111111"
POST = "22222222-2222-4222-8222-222222222222"
ASSET = "33333333-3333-4333-8333-333333333333"

class CommunityMediaTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.delivery = MagicMock()

    def test_missing_or_blocked_post_never_requests_grant(self):
        self.cur.fetchone.return_value = None
        self.assertIsNone(resolve_post_media(self.conn, OWNER, POST, self.delivery))
        self.delivery.resolve_published_asset.assert_not_called()
        self.assertIn("account_block", self.cur.execute.call_args.args[0])

    def test_grant_binds_exact_post_asset_and_owner(self):
        self.cur.fetchone.return_value = (ASSET, "video", "video/mp4")
        self.delivery.resolve_published_asset.return_value = "https://media.example/video?sig=temporary"
        result = resolve_post_media(self.conn, OWNER, POST, self.delivery)
        self.assertEqual(result["postId"], POST)
        self.delivery.resolve_published_asset.assert_called_once_with(
            self.conn, ASSET, purpose="media", expires_in_seconds=300,
            feed_item={"sourceType":"social_post","contentId":POST,"mediaType":"video"},
            account_id=OWNER)

    def test_insecure_grant_rejected(self):
        self.cur.fetchone.return_value = (ASSET, "video", "video/mp4")
        self.delivery.resolve_published_asset.return_value = "http://media.example/video"
        self.assertIsNone(resolve_post_media(self.conn, OWNER, POST, self.delivery))
