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
        avatar=stage(jpeg(128,128),"image/jpeg",avatar=True)["contentId"]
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
