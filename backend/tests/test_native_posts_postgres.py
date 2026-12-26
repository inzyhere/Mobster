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
class NativePosts(unittest.TestCase):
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

    def asset(self, kind="image", owner=None):
        cid = uid()
        self.db.execute("""INSERT INTO content_item
            (content_id,creator_account_id,media_type,mime_type,title,visibility,publication_state,
             rights_state,moderation_state,safety_state,availability_state,published_at,is_short)
            VALUES (%s,%s,%s,%s,'media','public','published','cleared','approved','unscanned',
                    'available',now(),%s)""", (cid,owner or self.author,kind,
                    dict(image="image/jpeg",video="video/mp4",audio="audio/mpeg")[kind], kind=="video"))
        return cid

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
        self.assertEqual(result["items"][0]["attachmentContentIds"], ids[:2]+ids[3:])
        for invalid in [[],ids*2,[ids[0],ids[0]],[ids[0],self.asset(owner=self.viewer)],[ids[0],self.asset("video")]]:
            with self.assertRaises(ValueError), self.db.transaction():
                self.repo.create_social_post(self.author,idempotency_key=uid(),post_type="image",attachment_content_ids=invalid)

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
            create(commentId=parent)
            reply = dict(commentId=uid(),parentId=parent)
            with self.assertRaises(ValueError):
                create(**reply)
            self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(parent,))
            create(**reply)
            create(**reply)
            self.assertEqual(list_comments(self.db,self.viewer,post)["items"][0]["replyCount"],1)
            self.assertEqual(list_comments(self.db,self.author,post)["items"][0]["replyCount"],0)
            self.assertEqual(len(list_comments(self.db,self.viewer,post,parent_id=parent)["items"]),1)
            self.assertFalse(list_comments(self.db,self.author,post,parent_id=parent)["items"])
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
        create(self.viewer, child, parentId=root)
        with self.assertRaisesRegex(ValueError, "reply target unavailable"):
            create(self.author, addressed, parentId=root, replyToId=child)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s", (child,))
        self.assertEqual(create(self.author, addressed, parentId=root, replyToId=child)["state"], "pending")
        own = list_comments(self.db, self.author, post, parent_id=root)["items"]
        self.assertEqual({item["commentId"] for item in own}, {child, addressed})
        self.assertTrue(all(item["parentId"] == root for item in own))
        self.assertEqual([item["commentId"] for item in list_comments(self.db, self.viewer, post,
            parent_id=root)["items"]], [child])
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
        with patch.dict("os.environ", {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"1", "MOBSTER_COMMENT_GIF_PROVIDER":"klipy"}), \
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
        change_comment(self.db, self.author, dict(action="create",postId=post,commentId=parent,body="Hello"))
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
