"""Real database isolation checks for a private, profile-only avatar."""
from unittest.mock import Mock

from backend.tests.test_native_posts_postgres import PostDatabase, uid
from backend.mobster.creator_assets import avatar_id, list_assets, resolve_asset, set_avatar
from backend.mobster.media_delivery import NeonMediaDeliveryAdapter
from backend.mobster.public_media_policy import AVATAR_STATEMENT


class ProfileOnlyAvatarIntegration(PostDatabase):
    def test_verified_private_avatar_is_visible_only_while_attached(self):
        asset, upload = uid(), uid()
        digest = "d" * 64
        key = f"private/fluxhub/immutable/{asset}/{digest}"
        version = f"sha256:{digest}:etag:fixture"
        self.db.execute("""INSERT INTO content_item
            (content_id,creator_account_id,source_type,media_type,mime_type,title,visibility,
             publication_state,rights_state,moderation_state,safety_state,availability_state,published_at,is_short)
            VALUES(%s,%s,'catalogue_asset','image','image/jpeg','Profile photo','private',
              'published','cleared','approved','unscanned','available',now(),false)""",(asset,self.author))
        self.db.execute("""INSERT INTO fluxhub_upload_session
            (upload_id,creator_account_id,idempotency_key,request_digest,display_name,declared_mime_type,
             expected_size_bytes,visibility,storage_provider,storage_upload_id,storage_object_key,state,
             verified_sha256,detected_mime_type,actual_size_bytes,object_version,content_id,expires_at,finalized_at)
            VALUES(%s,%s,%s,%s,'Profile photo','image/jpeg',1000,'private','fixture',%s,%s,'verified',
              %s,'image/jpeg',1000,%s,%s,now()+interval '1 hour',now())""",
            (upload,self.author,uid(),digest,upload,key,digest,version,asset))
        storage=Mock()
        storage.get_object_version.return_value=version
        storage.create_media_url.return_value=("https://signed.example.test/profile.jpg",300)
        delivery=NeonMediaDeliveryAdapter(storage)

        # A verified, private uploaded photo remains inaccessible unless it was
        # intentionally attested for profile use and is the active attachment.
        self.assertIsNone(resolve_asset(self.db,self.viewer,asset,delivery))
        with self.assertRaises(ValueError):
            set_avatar(self.db,self.author,{"assetId":asset})
        self.db.execute("""INSERT INTO content_asset_rights_declaration
            (declaration_id,content_id,creator_account_id,declaration_version,rights_basis,
             statement_version,attested,idempotency_key,request_sha256,review_state)
            VALUES(%s,%s,%s,1,'authorized',%s,true,%s,%s,'self_attested')""",
            (uid(),asset,self.author,AVATAR_STATEMENT,uid(),bytes(32)))
        self.assertIsNone(resolve_asset(self.db,self.viewer,asset,delivery))
        with self.assertRaises(ValueError):
            set_avatar(self.db,self.viewer,{"assetId":asset})
        self.assertEqual(set_avatar(self.db,self.author,{"assetId":asset}),{"avatarAssetId":asset})
        self.assertEqual(avatar_id(self.db,self.author),asset)
        grant=resolve_asset(self.db,self.viewer,asset,delivery)
        self.assertEqual(grant["url"],"https://signed.example.test/profile.jpg")
        self.assertEqual(grant["expiresInSeconds"],300)
        self.assertEqual(list_assets(self.db,self.viewer,self.author)["items"],[])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM social_post").fetchone()[0],0)
        with self.assertRaisesRegex(ValueError,"attachment unavailable"):
            self.repo.create_social_post(self.author,idempotency_key=uid(),post_type="image",
                                         attachment_content_id=asset,visibility="private")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM social_post").fetchone()[0],0)
        self.assertIsNone(delivery.resolve_published_asset(self.db,asset,purpose="download",
            expires_in_seconds=300,feed_item={"sourceType":"profile_avatar","contentId":asset,"mediaType":"image"},
            account_id=self.viewer))
        self.assertIsNone(delivery.resolve_published_asset(self.db,asset,purpose="media",
            expires_in_seconds=300,feed_item={"sourceType":"catalogue_asset","contentId":asset,"mediaType":"image"},
            account_id=self.viewer))
        # A block and a removal independently revoke future grants.
        self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",
                        (self.author,self.viewer))
        self.assertIsNone(resolve_asset(self.db,self.viewer,asset,delivery))
        self.db.execute("DELETE FROM account_block WHERE blocker_account_id=%s AND blocked_account_id=%s",
                        (self.author,self.viewer))
        set_avatar(self.db,self.author,{"assetId":None})
        self.assertIsNone(resolve_asset(self.db,self.viewer,asset,delivery))
        self.assertIsNone(avatar_id(self.db,self.author))
