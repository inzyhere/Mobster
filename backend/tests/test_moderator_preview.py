import unittest
from unittest.mock import MagicMock
from backend.mobster.moderation_dashboard import preview_asset
from backend.mobster.feed_repository import ModeratorAccessDenied
from backend.mobster.upload_outbox_worker import UploadOutboxWorker, InvalidScanEvidence

OWNER="11111111-1111-4111-8111-111111111111"
ASSET="22222222-2222-4222-8222-222222222222"
DIGEST="a"*64
KEY="private/fluxhub/immutable/"+ASSET+"/"+DIGEST
VERSION="sha256:"+DIGEST+":etag:version"

class ReviewPreviewTests(unittest.TestCase):
    def setUp(self):
        self.conn=MagicMock()
        self.cur=self.conn.cursor.return_value.__enter__.return_value
        self.storage=MagicMock()
        self.cur.fetchall.side_effect=lambda: [(OWNER,)] if "FOR SHARE OF a" in self.cur.execute.call_args.args[0] else [(ASSET,)]

    def test_permission_required(self):
        self.cur.fetchone.return_value=None
        with self.assertRaises(ModeratorAccessDenied):
            preview_asset(self.conn,OWNER,ASSET,self.storage)
        self.storage.create_media_url.assert_not_called()

    def test_only_clean_verified_immutable_asset(self):
        self.cur.fetchone.side_effect=[(1,),(KEY,VERSION,DIGEST,"video/mp4","video")]
        self.storage.get_object_version.return_value=VERSION
        self.storage.create_media_url.return_value=("https://media.example/object",120)
        self.assertEqual(preview_asset(self.conn,OWNER,ASSET,self.storage)["assetId"],ASSET)
        sql=next(call.args[0] for call in self.cur.execute.call_args_list if "content_safety_assessment" in call.args[0])
        self.assertIn("c.creator_account_id <> %s",sql)
        self.assertIn("c.safety_state = 'clean'",sql)
        self.assertIn("content_safety_assessment",sql)

    def test_private_preview_never_issues_direct_url(self):
        self.cur.fetchone.side_effect=[(1,),(KEY,VERSION,DIGEST,"video/mp4","video")]
        self.cur.fetchall.side_effect=[[(OWNER,)],[]]
        self.assertIsNone(preview_asset(self.conn,OWNER,ASSET,self.storage))
        self.storage.create_media_url.assert_not_called()

    def test_stale_version_fails_closed(self):
        self.cur.fetchone.side_effect=[(1,),(KEY,VERSION,DIGEST,"video/mp4","video")]
        self.storage.get_object_version.return_value="changed"
        self.assertIsNone(preview_asset(self.conn,OWNER,ASSET,self.storage))
        self.storage.create_media_url.assert_not_called()

    def test_expired_claim_cannot_write(self):
        worker=UploadOutboxWorker(lambda:self.conn,self.storage,worker_id="test")
        self.cur.fetchone.return_value=None
        with self.assertRaises(InvalidScanEvidence):
            worker._assert_active_claim(self.cur,(ASSET,None,None,None,2))
        self.assertIn("attempts = %s AND lease_until > clock_timestamp()",self.cur.execute.call_args.args[0])
