"""Exercise real SQL in a disposable schema, including the v59 upgrade."""
import os
import unittest
import uuid

from backend.mobster.comment_service import change_comment, list_comments
from backend.mobster.community_reactions import set_post_like
from backend.mobster.community_service import annotate_posts, list_text_posts
from backend.mobster.direct_publication import video_metadata
from backend.mobster.feed_repository import PostgresFeedRepository, IdempotencyConflict
from backend.mobster.migrations import apply_migrations
from backend.mobster.report_service import submit_report
from backend.mobster.creator_suppression_service import add_suppressions


def uid():
    return str(uuid.uuid4())


class Routing(unittest.TestCase):
    def test_limits(self):
        for w, h, duration, short in [(720,1280,180000,True),(1920,1080,5000,False),
                                      (720,720,1234,False),(720,1280,180001,False)]:
            self.assertEqual(video_metadata(dict(width=w,height=h,durationMs=duration)), (duration,short))
        for bad in [True, 0, -1, 16385, "720"]:
            with self.assertRaises(ValueError):
                video_metadata(dict(width=bad,height=1280,durationMs=2000))


@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class PostDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg import sql
        cls.db = psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"])
        schema = sql.Identifier("native_posts_" + uuid.uuid4().hex)
        cls.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        cls.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        cls.db.commit()

        def clean():
            cls.db.rollback()
            cls.db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            cls.db.commit()
            cls.db.close()

        cls.addClassCleanup(clean)
        apply_migrations(cls.db)
        assert not apply_migrations(cls.db)

    def setUp(self):
        self.addCleanup(self.db.rollback)
        self.author, self.viewer = uid(), uid()
        self.repo = PostgresFeedRepository(self.db, os.urandom(32))
        for user in (self.author, self.viewer):
            self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)", (user,"u"+user[:8]))


class CarouselHttp(PostDatabase):
    def test_staged_mixed_upload_retry_and_parent_lifecycle(self):
        import hashlib
        import io
        import shutil
        import subprocess
        import psycopg
        from PIL import Image
        from backend.mobster.http_api import FeedHttpApi
        from backend.mobster.media_delivery import NeonMediaDeliveryAdapter
        from backend.mobster.asset_download_service import create_published_owner_download, visual_download_policy
        from backend.tests.test_http_api import FeedHttpApiTests
        from backend.mobster.community_service import edit_caption, shared_post, resolve_post_media
        from backend.mobster.report_service import withdraw_post
        from backend.mobster.storage_lifecycle import expire_post_drafts, cleanup_post_drafts
        from backend.mobster.neon_object_storage import NeonObjectStorage
        from backend.tests.test_upload_service import FakeStorage

        class Store(FakeStorage):
            objects = {}
            PROVIDER = "test-provider"

            def delete_expired_post_upload(self, owner, upload, cid, digest, version):
                del self.objects[f"private/fluxhub/immutable/{cid}/{digest}"]
                del self.objects[f"private/mobster/{owner}/{upload}"]

            def create_resumable_upload(self, **kwargs):
                return dict(super().create_resumable_upload(**kwargs), storage_upload_id=kwargs["upload_id"])

            def promote_object(self, source, cid, digest, version):
                key = f"private/fluxhub/immutable/{cid}/{digest}"
                self.objects[key] = self.objects[source]
                return key, self.get_object_version(key, digest)

            def get_object_version(self, key, digest):
                return "sha256:" + hashlib.sha256(self.objects[key]).hexdigest() + ":etag:v1"

            def create_media_url(self, key, mime, expires_in):
                return "https://media.example/" + key, expires_in

            def inspect_completed_upload(self, *, object_key, storage_upload_id):
                raw = self.objects[object_key]
                return dict(actual_size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                            detected_mime_type=NeonObjectStorage._detect_mime(raw),
                            object_version=self.get_object_version(object_key, None))

        store = Store()
        job = uid()

        self.db.execute("INSERT INTO account_follow(follower_account_id,followed_account_id) VALUES (%s,%s)",
                        (self.viewer,self.author))
        schema = self.db.execute("SELECT current_schema()").fetchone()[0]
        self.db.commit()

        def connect():
            return psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"],
                                   options="-c lock_timeout=3000 -c search_path="+schema)

        delivery = NeonMediaDeliveryAdapter(store)
        client = FeedHttpApiTests()
        client.app = FeedHttpApi(connect, os.urandom(32),
            {"author":self.author,"viewer":self.viewer}.get, upload_storage=store, media_delivery=delivery)

        def call(path, body=None, key=None, user="author", expected=200, query=""):
            headers = {"Authorization":"Bearer "+user}
            if key:
                headers["Idempotency-Key"] = key
            status, data = client.request(path, method="POST" if body is not None else "GET",
                                          headers=headers, payload=body, query=query)
            self.assertEqual(int(status["status"][:3]), expected, data)
            return data

        def stage(data, mime, rejected=False):
            key = uid()
            request = dict(displayName="file", declaredMimeType=mime, sizeBytes=len(data),
                           visibility="public", publishImmediately=True)
            session = call("/uploads",request,key,expected=201)
            store.objects[store.created[-1]["object_key"]] = data
            result = call("/uploads/"+session["uploadId"]+"/finalize",
                          dict(sha256=hashlib.sha256(data).hexdigest(), publishImmediately=True,
                               postJob=job, attested=True),key+"-final",expected=200 if rejected else 202)
            replay = call("/uploads",request,key)
            self.assertEqual(replay["contentId"], result.get("contentId"))
            if not rejected:
                recovered = call("/catalogue/assets/" + replay["contentId"])
                self.assertEqual(recovered["publicationState"], "draft")
                self.assertEqual(recovered["contentId"], result["contentId"])
            return result

        def clip(color):
            return subprocess.check_output(["ffmpeg","-loglevel","error","-f","lavfi","-i",
                "color="+color+":s=32x32:d=0.2","-an","-c:v","mpeg4","-movflags",
                "frag_keyframe+empty_moov","-f","mp4","pipe:1"])

        if not shutil.which("ffmpeg"):
            self.skipTest("silent MP4 fixture requires ffmpeg")
        image = io.BytesIO()
        Image.new("RGB",(16,16),"blue").save(image,format="PNG")
        call("/social/posts",{},uid(),user="invalid",expected=401)
        self.assertEqual(stage(b"bogus", "image/png",True)["state"], "rejected")
        first = stage(clip("red"), "video/mp4")
        self.assertEqual(first["publicationState"], "draft")
        photo = stage(image.getvalue(), "image/png")["contentId"]
        video = stage(clip("green"), "video/mp4")["contentId"]
        ids = [first["contentId"], photo, video]
        self.assertFalse(self.repo.get_ranked_feed(account_id=self.viewer)["items"])
        def publish(key, sequence):
            return self.repo.create_social_post(self.author,idempotency_key=key,
                post_type="video", body="Caption", attachment_content_ids=sequence)
        for key, sequence in [(uid(),ids),(job,ids+[uid()]),(job,ids+[photo])]:
            with self.assertRaises(ValueError), self.db.transaction():
                publish(key,sequence)
        self.assertFalse(list_text_posts(self.db,self.viewer)["items"])
        request = dict(postType="video",body="Caption",attachmentContentIds=ids,visibility="public")
        call("/social/posts",request,job,user="viewer",expected=400)
        parent = call("/social/posts",request,job,expected=201)["postId"]
        self.assertEqual(call("/social/posts",request,job,expected=201)["postId"],parent)
        self.assertEqual(publish(job,ids)["postId"],parent)
        with self.assertRaises(IdempotencyConflict):
            publish(job,ids[::-1])
        self.assertEqual(self.db.execute("SELECT content_id::text FROM mobster_publication_notice_job").fetchall(),[(parent,)])
        from backend.mobster.publication_notifications import drain_publication_notices
        from backend.mobster.notification_service import inbox
        from backend.mobster.creator_profile_service import get_account_profile
        self.assertEqual(drain_publication_notices(connect),1)
        self.assertEqual(drain_publication_notices(connect),0)
        self.assertEqual([n["postId"] for n in inbox(self.db,self.viewer)["items"]
                          if n["kind"]=="creator_publication"],[parent])
        self.assertEqual(get_account_profile(self.db,self.author)["publishedCount"],1)
        page = call("/feed",user="viewer",query="surface=home&limit=6")
        self.assertEqual([item["contentId"] for item in page["items"]], [parent])
        profile = call("/community/profiles/"+self.author+"/posts",user="viewer")
        self.assertEqual(len(profile["items"]),1)
        for row in (page["items"][0],profile["items"][0],call("/community/posts/"+parent,user="viewer")):
            self.assertEqual(row["attachmentContentIds"],ids)
            self.assertEqual(row["attachmentMediaTypes"],["video","image","video"])
        for position, expected in enumerate(ids):
            path = "/community/media/"+parent+("/"+str(position) if position else "")
            grant = call(path,{},user="viewer")
            self.assertIn(expected,grant["url"])
            self.assertEqual(create_published_owner_download(self.db,delivery,self.author,
                             parent if not position else expected,post=not position)["contentId"],expected)
            self.assertEqual(grant["attachmentContentId"],expected)
        # Public viewing is not a distribution license. Only explicit creator
        # permission, current audience eligibility, and verified bytes qualify.
        with self.assertRaises(PermissionError):
            create_published_owner_download(self.db,delivery,self.viewer,parent,post=True)
        with self.assertRaises(PermissionError):
            visual_download_policy(self.db,self.viewer,ids[0],{"enabled":True,"attested":True})
        with self.assertRaises(ValueError):
            visual_download_policy(self.db,self.author,ids[0],{"enabled":True})
        self.assertTrue(visual_download_policy(self.db,self.author,ids[0],
                        {"enabled":True,"attested":True})["enabled"])
        self.assertEqual(create_published_owner_download(self.db,delivery,self.viewer,
                         parent,post=True)["contentId"],ids[0])
        # Another attachment has not been authorized.
        with self.assertRaises(PermissionError):
            create_published_owner_download(self.db,delivery,self.viewer,ids[1])
        self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",(self.author,self.viewer))
        with self.assertRaises(PermissionError):
            create_published_owner_download(self.db,delivery,self.viewer,parent,post=True)
        self.db.execute("DELETE FROM account_block WHERE blocker_account_id=%s AND blocked_account_id=%s",(self.author,self.viewer))
        self.db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')",(self.author,))
        with self.assertRaises(PermissionError):
            create_published_owner_download(self.db,delivery,self.viewer,parent,post=True)
        self.db.execute("DELETE FROM mobster_account_privacy WHERE account_id=%s",(self.author,))
        self.assertFalse(visual_download_policy(self.db,self.author,ids[0],{"enabled":False})["enabled"])
        with self.assertRaises(PermissionError):
            create_published_owner_download(self.db,delivery,self.viewer,parent,post=True)
        self.assertIsNone(resolve_post_media(self.db,self.viewer,parent,delivery,position=3))
        for _ in range(2):
            self.assertEqual(set_post_like(self.db,self.viewer,dict(postId=parent,liked=True))["likeCount"],1)
        self.assertEqual(shared_post(self.db,self.viewer,parent)["likeCount"],1)
        reference = "https://media.example/v1/community/media/" + parent
        for _ in range(2):
            call("/me/library/saved", dict(action="put", url=reference, title="Caption"), user="viewer")
        self.assertTrue(call("/me/library/state", dict(url=reference), user="viewer")["saved"])
        self.assertFalse(call("/me/library/state", dict(url=reference))["saved"])
        saved = call("/me/library/saved", user="viewer")["items"]
        self.assertEqual([row["url"] for row in saved], [reference])
        root, reply = uid(), uid()
        change_comment(self.db,self.viewer,dict(action="create",postId=parent,commentId=root,body="Root"))
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(root,))
        change_comment(self.db,self.author,dict(action="create",postId=parent,commentId=reply,
                                                parentId=root,body="Reply"))
        self.assertEqual(list_comments(self.db,self.author,parent)["items"][0]["replyCount"],1)
        from backend.mobster.notification_service import share_public_post
        for _ in range(2):
            share_public_post(self.db,self.author,dict(postId=parent,username="u"+self.viewer[:8]))
        self.assertEqual([n["postId"] for n in inbox(self.db,self.viewer)["items"]
                          if n["kind"]=="shared_with_you"],[parent])
        with self.assertRaises(ValueError):
            set_post_like(self.db,self.viewer,dict(postId=photo,liked=True))
        with self.assertRaises(ValueError):
            edit_caption(self.db,self.viewer,dict(postId=parent,body="wrong"))
        edit_caption(self.db,self.author,dict(postId=parent,body="New caption"))
        self.assertEqual(shared_post(self.db,self.viewer,parent)["body"],"New caption")
        with self.assertRaises(ValueError):
            withdraw_post(self.db,self.viewer,dict(postId=parent))
        withdraw_post(self.db,self.author,dict(postId=parent))
        self.assertIsNone(resolve_post_media(self.db,self.viewer,parent,delivery,position=1))
        self.assertFalse(self.repo.get_ranked_feed(account_id=self.viewer)["items"])
        job = uid()
        self.db.commit()
        orphan=stage(image.getvalue(), "image/png")["contentId"]
        self.assertEqual(expire_post_drafts(self.db),0)
        self.db.execute("UPDATE content_item SET updated_at=now()-interval '8 days' WHERE content_id=%s",(orphan,))
        self.assertEqual(expire_post_drafts(self.db),1)
        self.assertEqual(expire_post_drafts(self.db),0)
        self.assertEqual(cleanup_post_drafts(self.db,store),0)
        self.db.execute("""UPDATE fluxhub_upload_session SET created_at=now()-interval '9 days',
                         expires_at=now()-interval '8 days' WHERE content_id=%s""",(orphan,))
        self.assertEqual(cleanup_post_drafts(self.db,store),1)
        self.assertEqual(cleanup_post_drafts(self.db,store),0)
        self.assertTrue(all(orphan not in key for key in store.objects))


class NativePosts(PostDatabase):
    def asset(self, kind="image", owner=None):
        cid = uid()
        self.db.execute("""INSERT INTO content_item
            (content_id,creator_account_id,media_type,mime_type,title,visibility,publication_state,
             rights_state,moderation_state,safety_state,availability_state,published_at,is_short)
            VALUES (%s,%s,%s,%s,'media','public','published','cleared','approved','unscanned',
                    'available',now(),%s)""", (cid,owner or self.author,kind,
                    dict(image="image/jpeg",video="video/mp4",audio="audio/mpeg")[kind], kind=="video"))
        return cid

    def test_owner_delete_media_parent_comment_and_retry(self):
        from backend.mobster.report_service import delete_owned_content
        from backend.mobster.community_service import shared_post
        from backend.mobster.creator_assets import list_assets
        from backend.mobster.creator_profile_service import get_account_profile
        image, song, video = (self.asset(kind) for kind in ("image","audio","video"))
        parent=self.repo.create_social_post(self.author,idempotency_key=uid(),
                           post_type="image",attachment_content_id=image)["postId"]
        root,reply=uid(),uid()
        change_comment(self.db,self.viewer,dict(action="create",postId=parent,commentId=root,body="Root"))
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(root,))
        change_comment(self.db,self.author,dict(action="create",postId=parent,commentId=reply,body="Reply",parentId=root))
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(reply,))
        self.assertEqual(list_comments(self.db,self.viewer,parent)["items"][0]["replyCount"],1)
        with self.assertRaisesRegex(ValueError,"comment unavailable"):
            change_comment(self.db,self.viewer,dict(action="remove",commentId=reply))
        for _ in range(2):
            change_comment(self.db,self.author,dict(action="remove",commentId=reply))
        self.assertEqual(list_comments(self.db,self.viewer,parent)["items"][0]["replyCount"],0)
        with self.assertRaisesRegex(ValueError,"post unavailable"):
            delete_owned_content(self.db,self.viewer,dict(postId=parent))
        for _ in range(2):
            self.assertTrue(delete_owned_content(self.db,self.author,dict(postId=parent))["deleted"])
        with self.assertRaisesRegex(ValueError,"post unavailable"):
            shared_post(self.db,self.viewer,parent)
        self.assertIsNone(self.db.execute("SELECT deleted_at FROM content_item WHERE content_id=%s",(image,)).fetchone()[0])
        for cid in (song,video,image):
            with self.assertRaisesRegex(ValueError,"asset unavailable"):
                delete_owned_content(self.db,self.viewer,dict(assetId=cid))
            for _ in range(2):
                self.assertTrue(delete_owned_content(self.db,self.author,dict(assetId=cid))["deleted"])
            self.assertIsNotNone(self.db.execute("SELECT deleted_at FROM content_item WHERE content_id=%s",(cid,)).fetchone()[0])
        self.assertEqual(list_assets(self.db,self.viewer,self.author)["items"],[])
        self.assertEqual(get_account_profile(self.db,self.author)["posts"],[])
        self.assertEqual(self.repo.get_ranked_feed(account_id=self.viewer)["items"],[])

    def test_creator_media_short_flag_survives_public_api_annotation(self):
        from backend.mobster.creator_assets import list_assets
        short = self.asset("video")
        long = self.asset("video")
        self.db.execute("UPDATE content_item SET duration_ms=21154 WHERE content_id=%s",(short,))
        self.db.execute("UPDATE content_item SET duration_ms=360000,is_short=false WHERE content_id=%s",(long,))
        rows = list_assets(self.db,self.viewer,self.author)["items"]
        annotate_posts(self.db,self.viewer,rows)
        by_id = {row["assetId"]:row for row in rows}
        self.assertEqual((by_id[short]["durationMs"],by_id[short]["isShort"]),(21154,True))
        self.assertEqual((by_id[long]["durationMs"],by_id[long]["isShort"]),(360000,False))

    def test_reused_library_items_retained_after_parent_withdrawal(self):
        from backend.mobster.creator_profile_service import get_account_profile
        from backend.mobster.report_service import withdraw_post
        ids = [self.asset("image"), self.asset("video")]
        post = self.repo.create_social_post(self.author, idempotency_key=uid(),
                                            post_type="image", attachment_content_ids=ids)
        profile = get_account_profile(self.db, self.author)
        self.assertEqual(profile["publishedCount"], 1)
        self.assertEqual([row["contentId"] for row in profile["posts"]], [post["postId"]])
        withdraw_post(self.db, self.author, dict(postId=post["postId"]))
        profile = get_account_profile(self.db, self.author)
        self.assertEqual(profile["publishedCount"], 2)
        self.assertCountEqual([row["contentId"] for row in profile["posts"]], ids)

    def test_incomplete_carousel_does_not_hide_independent_assets(self):
        from backend.mobster.creator_profile_service import get_account_profile
        from backend.mobster.report_service import withdraw_post
        from backend.mobster.recommendation.vector_index import _PUBLIC
        ids = [self.asset("image"), self.asset("video"), self.asset("image")]
        post = self.repo.create_social_post(self.author, idempotency_key=uid(),
                                            post_type="image", attachment_content_ids=ids)
        self.assertEqual(get_account_profile(self.db, self.author)["publishedCount"], 1)
        # A withdrawn extra hides the parent, not the remaining independent uploads.
        withdraw_post(self.db, self.author, dict(assetId=ids[2]))
        profile = get_account_profile(self.db, self.author)
        self.assertCountEqual([r["contentId"] for r in profile["posts"]], ids[:2])
        self.assertEqual(profile["publishedCount"], 2)
        self.assertCountEqual([r["contentId"] for r in
                               self.repo.get_ranked_feed(account_id=self.viewer)["items"]], ids[:2])
        # Restoring the extra but withdrawing the cover also hides just the parent.
        self.db.execute("UPDATE content_item SET publication_state='published' WHERE content_id=%s",
                        (ids[2],))
        withdraw_post(self.db, self.author, dict(assetId=ids[0]))
        profile = get_account_profile(self.db, self.author)
        self.assertCountEqual([r["contentId"] for r in profile["posts"]], ids[1:])
        self.assertEqual(profile["publishedCount"], 2)
        self.assertNotIn(post["postId"], [r["contentId"] for r in profile["posts"]])
        # Post-owned videos must never consume independent catalogue vector slots.
        video = ids[1]
        self.db.execute("UPDATE content_item SET safety_state='clean' WHERE content_id=%s", (video,))
        query = """SELECT c.content_id FROM content_item c JOIN fluxhub_account a
                   ON a.account_id=c.creator_account_id WHERE c.content_id=%s AND """ + _PUBLIC
        self.assertIsNotNone(self.db.execute(query, (video,)).fetchone())
        self.db.execute("UPDATE content_item SET post_job=%s WHERE content_id=%s", (uid(), video))
        self.assertIsNone(self.db.execute(query, (video,)).fetchone())

    def test_gallery_page_and_withdrawal(self):
        ids = [self.asset() for _ in range(7)]
        key = uid()
        def publish(images):
            return self.repo.create_social_post(self.author, idempotency_key=key,
                post_type="image", body="caption", attachment_content_ids=images)
        post = publish(ids)
        self.assertEqual(publish(ids)["postId"], post["postId"])
        with self.assertRaises(IdempotencyConflict):
            publish(ids[::-1])
        page = self.repo.get_ranked_feed(account_id=self.viewer)
        annotate_posts(self.db,self.viewer,page["items"])
        self.assertEqual([i["attachmentContentIds"] for i in page["items"]], [ids])
        self.db.execute("UPDATE content_item SET publication_state='removed' WHERE content_id=%s", (ids[2],))
        result = list_text_posts(self.db,self.viewer,details=True)
        self.assertEqual(result["items"], [])
        for invalid in [[],ids*2,[ids[0],ids[0]],[ids[0],self.asset(owner=self.viewer)],[ids[0],self.asset("audio")]]:
            with self.assertRaises(ValueError), self.db.transaction():
                self.repo.create_social_post(self.author,idempotency_key=uid(),post_type="image",attachment_content_ids=invalid)

    def test_mixed_cover_types_single_media_and_video_collections(self):
        for kinds in (["image"], ["video"], ["audio"], ["image","video"], ["video","video"]):
            ids = [self.asset(kind) for kind in kinds]
            params = dict(attachment_content_ids=ids) if len(ids)>1 else dict(attachment_content_id=ids[0])
            post = self.repo.create_social_post(self.author,idempotency_key=uid(),post_type=kinds[0],**params)
            rows = list_text_posts(self.db,self.viewer,details=True)["items"]
            row = next(p for p in rows if p["postId"]==post["postId"])
            self.assertEqual((row["attachmentMediaTypes"],row["attachmentContentIds"]),(kinds,ids))
            self.assertEqual(row["isShort"], kinds == ["video"])
            if len(ids)>1:
                self.assertFalse(self.db.execute("SELECT is_short FROM content_item WHERE content_id=%s",
                                                 (post["postId"],)).fetchone()[0])

    def test_feedback_and_replies(self):
        for post in [self.asset(),self.asset("audio"),self.asset("video"),
                     self.repo.create_social_post(self.author,idempotency_key=uid(),post_type="text",body="Hello")["postId"]]:
            for reaction in ("like","like","dislike","none"):
                result = set_post_like(self.db,self.viewer,dict(postId=post,reaction=reaction))
                self.assertEqual(result["likeCount"], int(reaction == "like"))
                self.assertEqual(result["disliked"],reaction == "dislike")
            submit_report(self.db,self.viewer,dict(postId=post,reason="spam"))
            parent = uid()
            def create(**extra):
                return change_comment(self.db,self.viewer,dict(action="create",postId=post,body="Hello",**extra))
            self.assertEqual(create(commentId=parent)["state"],"approved")
            reply = dict(commentId=uid(),parentId=parent)
            self.assertEqual(create(**reply)["state"],"approved")
            self.assertEqual(create(**reply)["state"],"approved")
            self.assertEqual(list_comments(self.db,self.viewer,post)["items"][0]["replyCount"],1)
            self.assertEqual(list_comments(self.db,self.author,post)["items"][0]["replyCount"],1)
            self.assertEqual(len(list_comments(self.db,self.viewer,post,parent_id=parent)["items"]),1)
            self.assertEqual(len(list_comments(self.db,self.author,post,parent_id=parent)["items"]),1)
            change_comment(self.db,self.viewer,dict(action="remove",commentId=parent))
            with self.assertRaises(ValueError):
                list_comments(self.db,self.viewer,post,parent_id=parent)
            set_post_like(self.db,self.viewer,dict(postId=post,notInterested=True))
        self.assertFalse(self.repo.get_ranked_feed(account_id=self.viewer)["items"])

    def test_reply_to_reply_is_flat_and_rejects_blocked_or_deleted_target(self):
        post = self.asset("video")
        root, child, addressed = uid(), uid(), uid()
        def create(account, identifier, **extra):
            return change_comment(self.db, account, dict(action="create", postId=post,
                commentId=identifier, body="Reply", **extra))
        create(self.author, root)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s", (root,))
        # Pending legacy/media reply must stay unavailable until reviewed.
        self.db.execute("INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,parent_id,state) VALUES(%s,%s,%s,'Pending',%s,'pending')", (child,post,self.viewer,root))
        with self.assertRaisesRegex(ValueError, "reply target unavailable"):
            create(self.author, addressed, parentId=root, replyToId=child)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s", (child,))
        self.assertEqual(create(self.author, addressed, parentId=root, replyToId=child)["state"], "approved")
        own = list_comments(self.db, self.author, post, parent_id=root)["items"]
        self.assertEqual({item["commentId"] for item in own}, {child, addressed})
        self.assertTrue(all(item["parentId"] == root for item in own))
        self.assertEqual({item["commentId"] for item in list_comments(self.db, self.viewer, post,
            parent_id=root)["items"]}, {child,addressed})
        self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",
            (self.author, self.viewer))
        with self.assertRaisesRegex(ValueError, "reply target unavailable"):
            create(self.author, uid(), parentId=root, replyToId=child)
        self.db.execute("DELETE FROM account_block WHERE blocker_account_id=%s AND blocked_account_id=%s",
            (self.author, self.viewer))
        change_comment(self.db, self.viewer, dict(action="remove", commentId=child))
        with self.assertRaisesRegex(ValueError, "reply target unavailable"):
            create(self.author, uid(), parentId=root, replyToId=child)

    def test_comment_attachment_rejects_unverified_or_foreign_media(self):
        post = self.asset("video")
        for asset in (self.asset("image"), self.asset("image", owner=self.viewer),
                      self.asset("video", owner=self.viewer), uid(), "https://example.org/image.gif"):
            with self.assertRaises(ValueError):
                change_comment(self.db, self.viewer, dict(action="create",postId=post,
                    commentId=uid(),body="Media",attachmentId=asset))
        self.assertEqual(list_comments(self.db,self.viewer,post)["items"], [])
        comment = uid()
        change_comment(self.db,self.viewer,dict(action="create",postId=post,commentId=comment,body="Text"))
        self.assertIsNone(list_comments(self.db,self.viewer,post)["items"][0]["attachment"])

    def test_provider_gif_comment_lifecycle(self):
        from unittest.mock import patch
        from backend.mobster.comment_service import review_comment, moderation_queue, recent_comment_gifs
        post, comment, moderator = self.asset("video"), uid(), uid()
        self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                        (moderator, "u" + moderator[:8]))
        self.db.execute("INSERT INTO fluxhub_moderator(account_id,can_review_content) VALUES(%s,true)", (moderator,))
        gif = {"provider": "klipy", "id": "clap", "delivery": {
            "url": "https://static.klipy.com/a.gif?tracking=keep",
            "previewUrl": "https://static1.klipy.com/a.webp",
            "title": "Clap", "attribution": "Creator"}}
        payload = dict(action="create", postId=post, commentId=comment, body="", gif=gif)
        with patch.dict("os.environ", {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1", "MOBSTER_KLIPY_PRODUCTION_CLIENT_APP_KEY":"prod-test-fixture", "MOBSTER_COMMENT_GIF_PROVIDER":"klipy"}), \
                patch("backend.mobster.comment_service.lookup") as lookup:
            self.assertEqual(change_comment(self.db, self.viewer, payload)["state"], "pending")
            self.assertEqual(change_comment(self.db, self.viewer, payload)["state"], "pending")
            lookup.assert_not_called()
            self.assertEqual(list_comments(self.db, self.viewer, post)["items"][0]["gif"], gif)
            self.assertEqual(list_comments(self.db, self.author, post)["items"], [])
            self.assertEqual(moderation_queue(self.db, moderator)["items"][0]["gif"], gif)
            self.assertEqual(recent_comment_gifs(self.db, self.viewer, "klipy")["items"], [gif])
            self.assertEqual(recent_comment_gifs(self.db, self.author, "klipy")["items"], [])
            self.assertEqual(recent_comment_gifs(self.db, self.viewer, "gifs_so")["items"], [])
            with self.assertRaisesRegex(ValueError, "independent client inspection"):
                review_comment(self.db, moderator, {"commentId": comment, "decision": "approved"})
            with self.assertRaisesRegex(ValueError, "independent client inspection"):
                review_comment(self.db, moderator, {"commentId": comment, "decision": "approved",
                    "reviewedGif": {"provider": "klipy", "id": "clap"}})
            review_comment(self.db, moderator, {"commentId": comment, "decision": "approved", "reviewedGif":gif})
            lookup.assert_not_called()
            self.assertEqual(list_comments(self.db, self.author, post)["items"][0]["gif"], gif)
        change_comment(self.db, self.viewer, {"action": "remove", "commentId": comment})
        self.assertEqual(recent_comment_gifs(self.db, self.viewer, "klipy")["items"], [])
        self.assertEqual(self.db.execute("""SELECT state,external_gif_provider,external_gif_key,external_gif_delivery
            FROM mobster_post_comment WHERE comment_id=%s""", (comment,)).fetchone(),
            ("removed", None, None, None))

    def test_attachment_only_comment_contract_and_asset_deletion(self):
        from unittest.mock import patch
        from psycopg.errors import CheckViolation

        post = self.asset("video")
        asset = self.asset("image", owner=self.viewer)
        comment = uid()
        payload = dict(action="create", postId=post, commentId=comment, body="  ")
        with self.assertRaises(ValueError):
            change_comment(self.db, self.viewer, payload)
        with self.assertRaises(ValueError):
            change_comment(self.db, self.viewer, dict(payload, attachmentId=asset))
        # Isolate the verified-upload gate here; its rejection cases are covered separately.
        with patch("backend.mobster.comment_service._check_attachment") as gate:
            request = dict(payload, attachmentId=asset)
            first = change_comment(self.db, self.viewer, request)
            self.assertEqual(change_comment(self.db, self.viewer, request), first)
            gate.assert_called_with(unittest.mock.ANY, self.viewer, asset)
        self.assertEqual(self.db.execute(
            "SELECT body, state, attachment_content_id::text FROM mobster_post_comment WHERE comment_id=%s",
            (comment,)).fetchone(), ("", "pending", asset))
        with self.assertRaises(CheckViolation), self.db.transaction():
            self.db.execute("""INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body)
                VALUES (%s,%s,%s,'')""", (uid(),post,self.viewer))
        self.db.execute("DELETE FROM content_item WHERE content_id=%s", (asset,))
        self.assertEqual(self.db.execute(
            "SELECT state, attachment_content_id FROM mobster_post_comment WHERE comment_id=%s",
            (comment,)).fetchone(), ("removed", None))
        self.assertFalse(list_comments(self.db,self.viewer,post)["items"])

    def test_creator_cloud_comment_attachment_requires_exact_healthy_origin(self):
        from backend.mobster.storage_location_service import register_pending_location, mark_location_verified

        post = self.asset("video")
        asset = self.asset("image", owner=self.viewer)
        connection_id, upload_id, comment = uid(), uid(), uid()
        digest = "a" * 64
        self.db.execute("""INSERT INTO mobster_creator_cloud_connection
            (connection_id,owner_account_id,provider,provider_subject,sealed_credentials)
            VALUES (%s,%s,'backblaze_b2','test-subject',%s)""",
            (connection_id,self.viewer,b"test-only"))
        self.db.execute("""INSERT INTO mobster_creator_multipart_session
            (upload_id,owner_account_id,connection_id,provider,provider_subject,provider_bucket_id,
             bucket_name,provider_upload_id,size_bytes,part_size,state,completed_version_id,expires_at)
            VALUES (%s,%s,%s,'backblaze_b2','test-subject','bucket-id','test-bucket','remote-id',
                    1024,16777216,'completed','v1',now()+interval '1 day')""",
            (upload_id,self.viewer,connection_id))
        origin = register_pending_location(self.db,content_id=asset,content_sha256=digest,
            size_bytes=1024,mime_type="image/jpeg",provider_key="backblaze_b2",
            provider_class="user_owned",provider_object_ref="creator-upload:"+upload_id,
            owner_account_id=self.viewer,access_mode="signed")["storageLocationId"]
        self.db.execute("""INSERT INTO mobster_creator_upload_publication
            (upload_id,request_sha256,media_sha256,version_id,content_id,storage_location_id,state)
            VALUES (%s,%s,%s,'v1',%s,%s,'published')""",
            (upload_id,digest,digest,asset,origin))
        request = dict(action="create",postId=post,commentId=comment,body="",attachmentId=asset)
        with self.assertRaises(ValueError):
            change_comment(self.db,self.viewer,request)
        mark_location_verified(self.db,origin,observed_sha256=digest,observed_size_bytes=1024)
        with self.assertRaises(ValueError):
            change_comment(self.db,self.author,request)
        self.db.execute("UPDATE mobster_creator_multipart_session SET completed_version_id='v2' WHERE upload_id=%s",(upload_id,))
        with self.assertRaises(ValueError):
            change_comment(self.db,self.viewer,request)
        self.db.execute("UPDATE mobster_creator_multipart_session SET completed_version_id='v1' WHERE upload_id=%s",(upload_id,))
        self.assertEqual(change_comment(self.db,self.viewer,request)["state"],"pending")
        self.assertEqual(list_comments(self.db,self.viewer,post)["items"][0]["attachment"]["assetId"],asset)
        self.db.execute("""UPDATE mobster_creator_cloud_connection SET state='revoked',
            sealed_credentials=NULL WHERE connection_id=%s""",(connection_id,))
        self.assertIsNone(list_comments(self.db,self.viewer,post)["items"][0]["attachment"])
        with self.assertRaises(ValueError):
            change_comment(self.db,self.viewer,dict(request,commentId=uid()))

    def test_comment_likes_are_idempotent_and_visibility_gated(self):
        post = self.asset("video")
        other = self.asset("video")
        parent = uid()
        self.db.execute("INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,state) VALUES(%s,%s,%s,'Hello','pending')", (parent,post,self.author))
        def react(user, liked=True, target=post, comment=parent):
            return change_comment(self.db,user,dict(action="like",postId=target,commentId=comment,liked=liked))
        with self.assertRaises(ValueError):
            react(self.viewer)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(parent,))
        with self.assertRaises(ValueError):
            react(self.viewer,target=other)
        with self.assertRaises(ValueError):
            react(self.viewer,liked="true")
        for _ in range(2):
            result = react(self.viewer)
            self.assertTrue(result["liked"])
            self.assertEqual(result["likeCount"],1)
        self.assertTrue(list_comments(self.db,self.viewer,post)["items"][0]["liked"])
        self.assertFalse(list_comments(self.db,self.author,post)["items"][0]["liked"])
        self.assertEqual(react(self.author)["likeCount"],2)
        self.assertEqual(react(self.viewer,False)["likeCount"],1)
        self.assertEqual(react(self.viewer,False)["likeCount"],1)
        child = uid()
        change_comment(self.db,self.viewer,dict(action="create",postId=post,commentId=child,body="Reply",parentId=parent))
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(child,))
        self.assertTrue(react(self.author,comment=child)["liked"])
        self.assertEqual(list_comments(self.db,self.viewer,post,parent_id=parent)["items"][0]["likeCount"],1)
        change_comment(self.db,self.author,dict(action="remove",commentId=parent))
        with self.assertRaises(ValueError):
            react(self.viewer,comment=child)
        with self.assertRaises(ValueError):
            react(self.viewer)

    def test_player_and_post_share_reactions(self):
        from backend.mobster.library_service import change_entry, reaction_state
        post = self.asset("video")
        url = "https://mobster.example/v1/community/assets/" + post
        for kind in ("liked", "disliked"):
            result = change_entry(self.db,self.viewer,kind,dict(postId=post,url=url,action="put",title="Clip"))
            self.assertTrue(result[kind])
            self.assertTrue(reaction_state(self.db,self.viewer,url)[kind])
            rows = [{"assetId": post}]
            annotate_posts(self.db,self.viewer,rows)
            self.assertTrue(rows[0][kind])
            self.assertEqual(rows[0]["likeCount"], int(kind == "liked"))
        with self.assertRaises(ValueError):
            change_entry(self.db,self.viewer,"liked",dict(postId=post,url=url+"?secret=1",action="put",title="Clip"))
        self.db.execute("UPDATE content_item SET publication_state='removed' WHERE content_id=%s",(post,))
        change_entry(self.db,self.viewer,"disliked",dict(postId=post,url=url,action="remove"))
        self.assertFalse(reaction_state(self.db,self.viewer,url)["disliked"])

    def test_shorts_pagination_and_suppression(self):
        self.asset()
        expected = {self.asset("video") for _ in range(10)}
        page = self.repo.get_ranked_feed(account_id=self.viewer,surface="shorts",limit=2)
        seen = []
        for _ in range(10):
            seen.extend(i["contentId"] for i in page["items"])
            if not page["nextCursor"]:
                break
            page = self.repo.get_ranked_feed(page["feedSessionToken"],account_id=self.viewer,
                surface="shorts",limit=2,cursor=page["nextCursor"])
        self.assertCountEqual(seen,expected)
        add_suppressions(self.db,self.viewer,{"keys":["mobster:@id:"+self.author.encode().hex()]})
        self.assertFalse(self.repo.get_ranked_feed(account_id=self.viewer)["items"])


class PublicProfileCounts(PostDatabase):
    def test_visible_counts_match_lists_and_exclude_blocked_members(self):
        from backend.mobster.relationship_service import public_profile, list_relationships
        third = uid()
        self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                        (third, "u"+third[:8]))
        for source, destination in ((self.viewer, self.author), (third, self.author),
                                    (self.author, third)):
            self.db.execute("INSERT INTO account_follow(follower_account_id,followed_account_id) VALUES(%s,%s)",
                            (source,destination))
        self.repo.create_social_post(self.author, idempotency_key=uid(),post_type="text",body="Hello")
        profile = public_profile(self.db,self.viewer,self.author)
        self.assertEqual(profile["publishedCount"],len(list_text_posts(self.db,self.viewer,creator_id=self.author)["items"]))
        self.assertEqual(profile["followerCount"],2)
        self.assertEqual(profile["followingCount"],1)
        self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",
                        (self.viewer,third))
        profile = public_profile(self.db,self.viewer,self.author)
        self.assertEqual(profile["followerCount"],len(list_relationships(self.db,self.viewer,self.author,"followers")["items"]))
        self.assertEqual(profile["followingCount"],len(list_relationships(self.db,self.viewer,self.author,"following")["items"]))
        self.assertEqual((profile["followerCount"],profile["followingCount"]),(1,0))
