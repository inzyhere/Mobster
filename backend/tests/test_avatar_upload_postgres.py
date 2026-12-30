"""Disposable integration regression for private avatar and automatic video artwork."""
import base64
import hashlib
import io
import os
import shutil
import struct
import subprocess
import unittest
from types import SimpleNamespace

from backend.tests.test_native_posts_postgres import PostDatabase, uid

class AvatarUploadRegression(PostDatabase):
    def fixture(self):
        import psycopg
        from PIL import Image
        from backend.tests.test_http_api import FeedHttpApiTests
        from backend.tests.test_upload_service import FakeStorage
        from backend.mobster.http_api import FeedHttpApi
        from backend.mobster.media_delivery import NeonMediaDeliveryAdapter
        from backend.mobster.neon_object_storage import NeonObjectStorage

        class Store(FakeStorage):
            PROVIDER = "test-provider"
            bucket = "fixture"
            def __init__(self):
                super().__init__()
                self.objects = {}
                self.client = SimpleNamespace(get_object=self.read_object)

            def read_object(self, *, Bucket, Key):
                raw = self.objects[Key]
                return {"ContentLength": len(raw), "Body":io.BytesIO(raw)}

            def create_resumable_upload(self, **kwargs):
                return dict(super().create_resumable_upload(**kwargs), storage_upload_id=kwargs["upload_id"])

            def promote_object(self, source, cid, digest, version):
                assert self.get_object_version(source,digest) == version
                key = f"private/fluxhub/immutable/{cid}/{digest}"
                self.objects[key] = self.objects[source]
                return key, self.get_object_version(key,digest)

            def get_object_version(self, key, digest):
                return "sha256:" + hashlib.sha256(self.objects[key]).hexdigest() + ":etag:v1"

            def create_media_url(self, key, mime, expires_in):
                return "https://media.example/" + key, expires_in

            def inspect_completed_upload(self, *, storage_upload_id, object_key):
                raw = self.objects[object_key]
                return dict(actual_size_bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
                            detected_mime_type=NeonObjectStorage._detect_mime(raw),
                            object_version=self.get_object_version(object_key,None))

            verify_profile_avatar = NeonObjectStorage.verify_profile_avatar

        store=Store()
        schema=self.db.execute("SELECT current_schema()").fetchone()[0]
        self.db.commit()

        def connect():
            return psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"],
                                   options="-c lock_timeout=3000 -c search_path="+schema)
        client=FeedHttpApiTests()
        client.app=FeedHttpApi(connect,os.urandom(32),{"author":self.author,"viewer":self.viewer}.get,
                              upload_storage=store,media_delivery=NeonMediaDeliveryAdapter(store))
        def post(path, body, key=None, who="author", expected=200, query=""):
            headers={"Authorization":"Bearer "+who}
            if key: headers["Idempotency-Key"]=key
            status,data=client.request(path,method="POST",headers=headers,payload=body,query=query)
            self.assertEqual(int(status["status"][:3]),expected,data)
            return data

        def jpeg(w,h):
            out=io.BytesIO()
            Image.new("RGB",(w,h),(23,123,209)).save(out,"JPEG")
            return out.getvalue()

        def stage(data,mime,*,avatar=False,poster=None):
            key=uid()
            create=dict(displayName="Profile photo" if avatar else "Video",
                        declaredMimeType=mime,sizeBytes=len(data),
                        visibility="private" if avatar else "public",publishImmediately=True)
            if avatar: create["profileAvatar"]=True
            session=post("/uploads",create,key,expected=201)
            store.objects[store.created[-1]["object_key"]]=data
            payload=dict(sha256=hashlib.sha256(data).hexdigest(),publishImmediately=True,attested=True)
            if avatar: payload["profileAvatar"]=True
            if poster is not None:
                payload["automaticThumbnail"]=base64.b64encode(poster).decode()
            result=post("/uploads/"+session["uploadId"]+"/finalize",payload,key+"-final")
            retry=post("/uploads",create,key)
            self.assertEqual(retry["state"],result["state"])
            return result

        return post, stage, jpeg

    def test_terminal_avatar_rejected_then_clean_private_avatar_attached(self):
        post, stage, jpeg = self.fixture()
        clean=jpeg(256,256)
        icc=b"ICC_PROFILE\x00\x01\x01fixture"
        with_marker=clean[:2]+b"\xff\xe2"+struct.pack(">H",len(icc)+2)+icc+clean[2:]
        bad=stage(with_marker,"image/jpeg",avatar=True)
        self.assertEqual((bad["state"],bad["reason"]),("rejected","invalid_profile_photo"))
        good=stage(clean,"image/jpeg",avatar=True)
        self.assertEqual((good["state"],good["visibility"],good["publicationState"]),
                         ("verified","private","published"))
        aid=good["contentId"]
        post("/me/avatar",dict(assetId=aid),who="viewer",expected=400)
        self.assertEqual(post("/me/avatar",dict(assetId=aid))["avatarAssetId"],aid)
        self.assertEqual(post("/community/assets/"+aid,{},who="viewer")["assetId"],aid)
        feed=self.repo.get_ranked_feed(account_id=self.viewer)["items"]
        self.assertNotIn(aid, {item["contentId"] for item in feed})
        self.assertFalse(any(item["creatorId"] == self.author for item in feed))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM content_item WHERE content_id=%s",(aid,)).fetchone()[0],1)

    def test_private_creator_selected_avatar_only_visible_with_rls(self):
        from psycopg import sql
        post, stage, jpeg = self.fixture()
        avatar=stage(jpeg(256,256),"image/jpeg",avatar=True)["contentId"]
        ordinary=stage(jpeg(128,128),"image/jpeg")["contentId"]
        post("/me/avatar",dict(assetId=avatar))
        # No real accounts; the role is NOLOGIN and all changes roll back.
        if not self.db.execute("SELECT rolcreaterole OR rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0]:
            self.skipTest("requires temporary role creation in disposable DB")
        self.db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')",(self.author,))
        role=sql.Identifier("avatar_test_"+uid().replace("-",""))
        schema=sql.Identifier(self.db.execute("SELECT current_schema()").fetchone()[0])
        self.db.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOBYPASSRLS").format(role))
        self.db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema,role))
        self.db.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(schema,role))
        self.db.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        self.db.execute("SELECT set_config('mobster.viewer',%s,true)",(self.viewer,))
        self.assertTrue(self.db.execute("SELECT row_security_active('content_item')").fetchone()[0])
        rows=self.db.execute("SELECT content_id FROM content_item WHERE content_id IN (%s,%s)",(avatar,ordinary)).fetchall()
        self.assertEqual({str(row[0]) for row in rows},{avatar})
        self.db.execute("RESET ROLE")

    def test_follow_inbox_projection_matches_legacy_under_restricted_role(self):
        from psycopg import sql
        from unittest.mock import patch
        from backend.mobster.account_privacy import handle
        from backend.mobster.creator_assets import avatar_id
        from backend.mobster.ephemeral_api import Request

        post, stage, jpeg = self.fixture()
        avatar = stage(jpeg(256,256),"image/jpeg",avatar=True)["contentId"]
        post("/me/avatar",dict(assetId=avatar))
        other_users = [uid() for _ in range(52)]
        for i, user in enumerate(other_users):
            self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                            (user,"m_"+user[:8] if i==0 else "u"+user[:8]))
        # The selected private avatar is legitimate; a cross-owner pointer
        # must not be projected. Most requesters intentionally have no avatar.
        wrong_owner = other_users[0]
        self.db.execute("INSERT INTO mobster_profile_avatar(account_id,asset_id) VALUES(%s,%s)",
                        (wrong_owner,avatar))
        for user in [self.author] + other_users:
            self.db.execute("""INSERT INTO mobster_follow_request(requester_id,recipient_id,created_at)
                VALUES(%s,%s,'2026-01-01T00:00:00Z')""",(user,self.viewer))
        # Force genuine RLS for both query forms, including selected private
        # avatar projection, without altering the installed runtime grants.
        self.db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')",(self.author,))
        for a,b in ((self.viewer,other_users[-1]),(other_users[-2],self.viewer)):
            self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",(a,b))
        role=sql.Identifier("inbox_test_"+uid().replace("-",""))
        schema=sql.Identifier(self.db.execute("SELECT current_schema()").fetchone()[0])
        self.db.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOBYPASSRLS").format(role))
        self.db.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema,role))
        self.db.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(schema,role))
        self.db.execute(sql.SQL("SET LOCAL ROLE {}").format(role))
        try:
            self.db.execute("SELECT set_config('mobster.viewer',%s,true)",(self.viewer,))
            self.assertTrue(self.db.execute("SELECT row_security_active('content_item')").fetchone()[0])
            req=Request.__new__(Request)
            req.owner=self.viewer
            req.path="me/follow-requests"
            req.route=req.path.split("/")
            req.method="GET"
            req.api=SimpleNamespace(cursor_secret=b"synthetic-fixture-cursor")
            for limit in (1,20,50):
                req.params={"limit":[str(limit)]}
                with self.db.cursor() as c, patch.dict(os.environ,{"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED":"false"}), patch(
                    "backend.mobster.creator_assets.avatar_id",wraps=avatar_id
                ) as legacy_lookup:
                    old=handle(c,req)
                self.assertEqual(legacy_lookup.call_count,limit)
                with self.db.cursor() as c, patch.dict(os.environ,{"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED":"true"}), patch(
                    "backend.mobster.creator_assets.avatar_id",side_effect=AssertionError("nested avatar lookup")
                ):
                    new=handle(c,req)
                self.assertEqual(new,old)
                self.assertEqual(len(new["items"]),limit)
                self.assertIsNotNone(new["nextCursor"])
            req.params["cursor"]=[new["nextCursor"]]
            with self.db.cursor() as c, patch.dict(os.environ,{"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED":"true"}):
                tail=handle(c,req)
            self.assertEqual(len(tail["items"]),1)
            self.assertIsNone(tail["nextCursor"])
            all_items={str(item["accountId"]):item for item in new["items"]+tail["items"]}
            self.assertEqual(len(all_items),51)
            self.assertEqual(all_items[self.author]["avatarAssetId"],avatar)
            self.assertIsNone(all_items[wrong_owner]["avatarAssetId"])
            self.assertNotIn(other_users[-1],all_items)
            self.assertNotIn(other_users[-2],all_items)
            req.params={"limit":["50"],"cursorVersion":["2"]}
            with self.db.cursor() as c, patch.dict(os.environ,{"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED":"true"}):
                sought=handle(c,req)
                self.assertEqual(sought["items"],new["items"])
                self.assertTrue(sought["nextCursor"].startswith("fi2."))
                req.params["cursor"]=[sought["nextCursor"]]
                self.assertEqual(handle(c,req),tail)
        finally:
            self.db.execute("RESET ROLE")

    @unittest.skipUnless(shutil.which("ffmpeg"), "generated silent MP4 requires ffmpeg")
    def test_automatic_local_video_poster_published_atomically(self):
        from PIL import Image
        _, stage, jpeg = self.fixture()
        clip=subprocess.check_output(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
            "testsrc2=size=320x180:rate=12","-t","1","-an","-c:v","mpeg4",
            "-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"])
        video=stage(clip,"video/mp4",poster=jpeg(320,180))
        vid=video["contentId"]
        self.assertEqual(video["publicationState"],"published")
        row=self.db.execute("SELECT t.jpeg_bytes,c.has_thumbnail FROM mobster_custom_video_thumbnail t JOIN content_item c USING(content_id) WHERE c.content_id=%s",(vid,)).fetchone()
        self.assertIsNotNone(row)
        self.assertTrue(row[1])
        self.assertEqual(Image.open(io.BytesIO(row[0])).size,(320,180))

if __name__=="__main__": unittest.main()
