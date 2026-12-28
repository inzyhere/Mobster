"""Profile-only JPEG publication is independent of timeline publication."""
import base64
import hashlib
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import MagicMock, Mock, patch

from mobster.creator_assets import AVATAR_GATE, ASSET_GATE, resolve_asset
from mobster.feed_repository import PostgresFeedRepository
from mobster.neon_object_storage import NeonObjectStorage
from mobster.profile_photo_draft import handle_photo_draft
from mobster.public_media_policy import AVATAR_STATEMENT
from mobster.upload_service import PostgresUploadCoordinator

OWNER = "11111111-1111-4111-8111-111111111111"
UPLOAD = "22222222-2222-4222-8222-222222222222"
ASSET = "33333333-3333-4333-8333-333333333333"


def jpeg(size=(256, 256), exif=False):
    from PIL import Image
    image = Image.new("RGB", size, (63, 104, 137))
    buffer = BytesIO()
    if exif:
        info = image.getexif()
        info[270] = "private location marker"
        image.save(buffer, "JPEG", exif=info)
    else:
        image.save(buffer, "JPEG")
    return buffer.getvalue()


class ProfileAvatarPublicationTests(unittest.TestCase):
    def test_private_verified_avatar_not_public_catalogue(self):
        db = sqlite3.connect(":memory:")
        db.executescript("""
          CREATE TABLE content_item(content_id,creator_account_id,source_type,post_job,publication_state,
            rights_state,moderation_state,safety_state,availability_state,deleted_at,media_type,mime_type,visibility);
          CREATE TABLE fluxhub_upload_session(content_id,creator_account_id,state,actual_size_bytes,visibility);
          CREATE TABLE content_asset_rights_declaration(content_id,creator_account_id,review_state,attested,rights_basis,statement_version);
        """)
        db.execute("INSERT INTO content_item VALUES (?,?, 'catalogue_asset',NULL,'published','cleared','approved','unscanned','available',NULL,'image','image/jpeg','private')",(ASSET,OWNER))
        db.execute("INSERT INTO fluxhub_upload_session VALUES (?,?,'verified',1000,'private')",(ASSET,OWNER))
        def matches(gate):
            return db.execute("SELECT COUNT(*) FROM content_item c WHERE "+gate).fetchone()[0]
        self.assertEqual(matches(AVATAR_GATE),0) # normal private asset never eligible
        db.execute("INSERT INTO content_asset_rights_declaration VALUES (?,?,'self_attested',true,'authorized',?)",
                   (ASSET,OWNER,AVATAR_STATEMENT))
        self.assertEqual(matches(AVATAR_GATE),1)
        self.assertEqual(matches(ASSET_GATE),0)
        db.execute("UPDATE content_item SET moderation_state='removed'")
        self.assertEqual(matches(AVATAR_GATE),0)
        db.close()

    def test_bounded_jpeg_uses_exact_hash_dimensions_and_no_metadata(self):
        storage = object.__new__(NeonObjectStorage)
        storage.bucket = "test"
        storage.client = Mock()
        storage.get_object_version = Mock(return_value="version")
        for data, expected in ((jpeg(),True),(jpeg((257,256)),False),(jpeg(exif=True),False),
                               (b"\xff\xd8\xffnot a photo",False)):
            body=BytesIO(data)
            storage.client.get_object.return_value={"ContentLength":len(data),"Body":body}
            self.assertEqual(storage.verify_profile_avatar("staging",hashlib.sha256(data).hexdigest(),
                               len(data),"version"),expected)
            self.assertTrue(body.closed)
        storage.get_object_version.return_value="changed"
        self.assertFalse(storage.verify_profile_avatar("staging","0"*64,10,"version"))

    def test_bounded_avatar_accepts_valid_short_stream_reads(self):
        class PartialBody(BytesIO):
            def read(self, n=-1):
                return super().read(min(37, n) if n >= 0 else 37)
        data = jpeg()
        storage = object.__new__(NeonObjectStorage)
        storage.bucket = "fixture"
        storage.client = Mock()
        storage.get_object_version = Mock(return_value="version")
        body = PartialBody(data)
        storage.client.get_object.return_value = {"ContentLength":len(data), "Body":body}
        self.assertTrue(storage.verify_profile_avatar("staging",
            hashlib.sha256(data).hexdigest(),len(data),"version"))
        self.assertTrue(body.closed)

    def test_mobile_encoder_icc_marker_rejected_and_clean_srgb_accepted(self):
        import struct
        data = jpeg()
        # Model an Android wide-gamut encoder's ICC application segment; the
        # original strict server gate must remain intact after the client fix.
        marker = b"ICC_PROFILE\x00\x01\x01" + b"test color profile"
        with_icc = data[:2] + b"\xff\xe2" + struct.pack(">H", len(marker) + 2) + marker + data[2:]
        storage = object.__new__(NeonObjectStorage)
        storage.bucket = "fixture"
        storage.client = Mock()
        storage.get_object_version = Mock(return_value="version")
        for photo, valid in ((with_icc, False), (data, True)):
            storage.client.get_object.return_value = {
                "ContentLength": len(photo), "Body": BytesIO(photo)}
            self.assertEqual(storage.verify_profile_avatar("staging",
                hashlib.sha256(photo).hexdigest(), len(photo), "version"), valid)

    def test_thumbnail_draft_accepts_verified_email_but_never_publishes(self):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = (1,)
        result = handle_photo_draft(conn,OWNER,{"action":"upload",
            "jpeg":base64.b64encode(jpeg()).decode()})
        self.assertEqual(result,{"status":"private_draft"})
        q, args = cur.execute.call_args_list[0].args
        self.assertIn("mobster_verified_account_email",q)
        self.assertIn("mobster_verified_account_phone",q)
        self.assertEqual(args,(OWNER,OWNER))
        self.assertFalse(any("content_item" in call.args[0] for call in cur.execute.call_args_list))

    def test_direct_private_avatar_uses_verified_storage_and_attestation(self):
        conn=MagicMock()
        cur=conn.cursor.return_value.__enter__.return_value
        cur.rowcount=1
        storage=Mock()
        data=jpeg()
        digest=hashlib.sha256(data).hexdigest()
        cur.fetchone.return_value=("Profile photo","image/jpeg",len(data),"private","storage","staging",
            "test","uploading",None,None,datetime.now(timezone.utc)+timedelta(hours=1),None)
        storage.PROVIDER="test"
        storage.inspect_completed_upload.return_value={"actual_size_bytes":len(data),"sha256":digest,
            "detected_mime_type":"image/jpeg","object_version":"version"}
        storage.verify_profile_avatar.return_value=True
        repo=Mock()
        repo.get_catalogue_asset_status.side_effect=[{"publicationState":"draft"},{"publicationState":"published","visibility":"private"}]
        repo.submit_asset_rights_declaration.return_value={"declarationId":"declaration"}
        service=PostgresUploadCoordinator(conn,storage)
        with patch("mobster.direct_publication.promote_direct",return_value=("immutable","immutable-version")), \
             patch("mobster.storage_location_service.register_verified_upload_origin"):
            result=service.finalize(OWNER,UPLOAD,idempotency_key="avatar-finalize-0001",sha256=digest,
                immediate=True,attestation=True,repository=repo,profile_avatar=True)
        self.assertEqual(result["publicationState"],"published")
        self.assertEqual(result["visibility"],"private")
        storage.verify_profile_avatar.assert_called_once_with("staging",digest,len(data),"version")
        self.assertEqual(repo.submit_asset_rights_declaration.call_args.kwargs["statement_version"],AVATAR_STATEMENT)
        inserted=[call.args for call in cur.execute.call_args_list if "INSERT INTO content_item" in call.args[0]]
        self.assertEqual(len(inserted),1)
        self.assertEqual(inserted[0][1][-1],"private")
        self.assertNotIn("social_post",inserted[0][0])

    def test_automatic_video_poster_capacity_never_blocks_publication(self):
        image = jpeg((320, 180))
        digest = hashlib.sha256(b"synthetic video bytes").hexdigest()
        for quota_full in (False, True):
            conn=MagicMock()
            cur=conn.cursor.return_value.__enter__.return_value
            cur.rowcount=1
            storage=Mock(PROVIDER="test")
            cur.fetchone.return_value=("Clip","video/mp4",1000,"public","storage","staging",
                "test","uploading",None,None,datetime.now(timezone.utc)+timedelta(hours=1),None)
            storage.inspect_completed_upload.return_value={"actual_size_bytes":1000,"sha256":digest,
                "detected_mime_type":"video/mp4","object_version":"version"}
            repo=Mock()
            repo.get_catalogue_asset_status.side_effect=[{"publicationState":"draft"},{"publicationState":"published","visibility":"public"}]
            repo.submit_asset_rights_declaration.return_value={"declarationId":"declaration"}
            service=PostgresUploadCoordinator(conn,storage)
            with patch("mobster.direct_publication.promote_direct",return_value=("immutable","immutable-version")), \
                 patch("mobster.storage_location_service.register_verified_upload_origin"), \
                 patch("mobster.custom_video_thumbnail.reserve_capacity",side_effect=ValueError("full") if quota_full else None), \
                 patch("mobster.custom_video_thumbnail.store") as store:
                result=service.finalize(OWNER,UPLOAD,idempotency_key="auto-poster-0001",sha256=digest,
                    immediate=True,attestation=True,repository=repo,automatic_thumbnail=image)
                self.assertEqual(result["publicationState"],"published")
                self.assertEqual(store.call_count, 0 if quota_full else 1)

    def test_profile_avatar_rejects_invalid_input_before_publication(self):
        conn=MagicMock()
        cur=conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=("Profile photo","image/png",1000,"public","storage","staging",
            "test","uploading",None,None,datetime.now(timezone.utc)+timedelta(hours=1),None)
        storage=Mock()
        service=PostgresUploadCoordinator(conn,storage)
        with self.assertRaisesRegex(ValueError,"private bounded JPEG"):
            service.finalize(OWNER,UPLOAD,idempotency_key="avatar-finalize-0001",sha256="a"*64,
                immediate=True,attestation=True,repository=Mock(),profile_avatar=True)
        storage.inspect_completed_upload.assert_not_called()

    def test_active_profile_photo_uses_separate_grant_scope(self):
        conn=MagicMock()
        cur=conn.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[None,("image","image/jpeg")]
        delivery=Mock()
        delivery.resolve_published_asset.return_value="https://media.example/photo"
        self.assertEqual(resolve_asset(conn,OWNER,ASSET,delivery)["assetId"],ASSET)
        delivery.resolve_published_asset.assert_called_once_with(conn,ASSET,purpose="media",expires_in_seconds=300,
            feed_item={"sourceType":"profile_avatar","contentId":ASSET,"mediaType":"image"},account_id=OWNER)
        q=cur.execute.call_args_list[-1].args[0]
        self.assertIn("mobster_profile_avatar",q)
        self.assertIn("account_block",q)
        self.assertIn("viewer.account_status='active'",q)

    def test_manual_status_never_advertises_unscanned_or_staged_asset(self):
        conn=MagicMock()
        cur=conn.cursor.return_value.__enter__.return_value
        repository=PostgresFeedRepository(conn, b"x" * 32)
        for safety, job, expected in (("clean",None,True),("unscanned",None,False),("clean",UPLOAD,False)):
            cur.fetchone.return_value=("image","image/jpeg","Photo","private","draft","cleared","approved",
                safety,"available",datetime.now(timezone.utc),None,job)
            self.assertEqual(repository.get_catalogue_asset_status(OWNER,ASSET)["publishable"],expected)
