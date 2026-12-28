"""Shared external identity must not persist tracking or credentials."""
import unittest
import uuid
from backend.mobster.discussion_targets import canonical_external_key


class DiscussionIdentityTests(unittest.TestCase):
    def test_youtube_aliases_share_one_thread(self):
        for url in ("https://www.youtube.com/watch?v=abcdefghijk&t=12",
                    "https://youtu.be/abcdefghijk?si=secret",
                    "https://m.youtube.com/shorts/abcdefghijk",
                    "https://www.youtube-nocookie.com/embed/abcdefghijk"):
            self.assertEqual(canonical_external_key(url), "youtube:abcdefghijk")

    def test_music_pages_share_public_provider_identity(self):
        cases = {
            "https://soundcloud.com/example-artist/example-track": "soundcloud:example-artist/example-track",
            "https://www.soundcloud.com/example-artist/example-track/": "soundcloud:example-artist/example-track",
            "https://example.bandcamp.com/track/example-track": "bandcamp:example/example-track",
            "https://commons.wikimedia.org/wiki/File%3AExample%20Audio.ogg": "commons-audio:Example_Audio.ogg",
            "https://commons.wikimedia.org/wiki/File:Example_Audio.ogg": "commons-audio:Example_Audio.ogg",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(canonical_external_key(url), expected)

    def test_music_private_or_delivery_urls_cannot_create_index_fallback(self):
        from unittest.mock import Mock
        from backend.mobster.discussion_targets import external_discussion_key
        for url in (
            "https://soundcloud.com/example/sets",
            "https://soundcloud.com/example/track?secret_token=private",
            "https://example.bandcamp.com/album/example",
            "https://example.bandcamp.com/track/example?token=private",
            "https://commons.wikimedia.org/wiki/File:Example.jpg",
            "https://upload.wikimedia.org/wikipedia/commons/a/ab/Example.ogg",
            "https://soundcloud.com/example/track?signature=private",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                cursor=Mock()
                external_discussion_key(cursor,url)
            cursor.execute.assert_not_called()

    def test_social_aliases_and_clip_identity(self):
        self.assertEqual(canonical_external_key("https://www.instagram.com/reel/AbCd_?igsh=hidden"),
                         canonical_external_key("https://instagram.com/p/AbCd_"))
        self.assertEqual(canonical_external_key("https://twitter.com/user/status/123/video/1"),
                         canonical_external_key("https://x.com/user/status/123"))
        self.assertNotEqual(canonical_external_key("https://x.com/user/status/123/video/2"),
                            canonical_external_key("https://x.com/user/status/123"))
        self.assertEqual(canonical_external_key("https://facebook.com/watch/?v=123"),
                         canonical_external_key("https://m.facebook.com/reel/123"))

    def test_peertube_namespaces(self):
        ident = str(uuid.uuid4())
        watch = "https://tube.example.org/videos/watch/" + ident
        embed = "https://tube.example.org/videos/embed/" + ident
        self.assertEqual(canonical_external_key(watch), canonical_external_key(embed))
        self.assertNotEqual(canonical_external_key(watch),
                            canonical_external_key(watch.replace("tube.example.org","other.example.org")))

    def test_public_audio_provider_identity_and_realtime_scope(self):
        from backend.mobster.discussion_targets import valid_scope_external_key
        cases = {
            "https://soundcloud.com/example-artist/example-track": "soundcloud:example-artist/example-track",
            "https://example.bandcamp.com/track/example-track": "bandcamp:example/example-track",
            "https://commons.wikimedia.org/wiki/File%3AExample%20Audio.ogg": "commons-audio:Example_Audio.ogg",
        }
        for url, key in cases.items():
            self.assertEqual(canonical_external_key(url), key)
            self.assertTrue(valid_scope_external_key(key))
        for url in (
            "https://soundcloud.com/example/sets",
            "https://soundcloud.com/example/track?secret_token=private",
            "https://example.bandcamp.com/album/example",
            "https://example.bandcamp.com/track/example?token=private",
            "https://upload.wikimedia.org/wikipedia/commons/a/ab/example.ogg",
            "https://commons.wikimedia.org/wiki/File:example.jpg",
            "https://commons.wikimedia.org/wiki/File:private%2Fexample.ogg",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_external_key(url)

    def test_rejects_unknown_and_credentials(self):
        for url in ("https://evil.example/watch?v=abcdefghijk",
                    "http://youtube.com/watch?v=abcdefghijk",
                    "https://user:pass@youtube.com/watch?v=abcdefghijk",
                    "https://youtube.com:8080/watch?v=abcdefghijk",
                    "https://youtube.com/watch?v=invalid", "https://fb.watch/short",
                    "https://127.0.0.1/videos/watch/" + str(uuid.uuid4())):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_external_key(url)


    def test_indexed_video_requires_fresh_safe_index_record(self):
        from unittest.mock import Mock
        from hashlib import sha256
        from backend.mobster.discussion_targets import indexed_external_key
        cur = Mock()
        url = "https://publisher.example/watch/123?episode=2&utm_source=test"
        key = "https://publisher.example/watch/123?episode=2"
        cur.fetchone.return_value = (key,)
        self.assertEqual(indexed_external_key(cur, url),
                         "indexed:" + sha256(key.encode()).hexdigest())
        self.assertEqual(cur.execute.call_args.args[1], (key,))
        self.assertIn("mobster_public_video_search_document", cur.execute.call_args.args[0])
        cur.fetchone.return_value = None
        with self.assertRaises(ValueError):
            indexed_external_key(cur, url)

    def test_indexed_fallback_rejects_documents_and_provider_aliases(self):
        from unittest.mock import Mock
        from backend.mobster.discussion_targets import indexed_external_key
        cur = Mock()
        for url in ("https://publisher.example/blog/video", "https://publisher.example/search?q=video",
                    "https://fb.watch/abc", "https://youtube.com/watch?v=invalid",
                    "https://user:password@publisher.example/watch/123"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                indexed_external_key(cur, url)
        cur.execute.assert_not_called()

    def test_signed_private_direct_media_links_rejected_before_lookup(self):
        from unittest.mock import Mock
        from backend.mobster.discussion_targets import external_discussion_key
        cur = Mock()
        for url in (
            "https://host.internal/watch/1", "https://127.0.0.1/watch/1",
            "https://publisher.example/watch/123?%74oken=secret",
            "https://publisher.example/watch/123?X-Amz-Signature=secret",
            "https://publisher.example/watch/file.mp4",
            "https://publisher.example/watch/file.m4s",
            "https://publisher.example/watch/file%2Emp4",
            "https://publisher.example/watch/../private",
            "https://youtu.be/abcdefghijk?signature=secret",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                external_discussion_key(cur, url)
        cur.execute.assert_not_called()

    def test_canonical_index_aliases_use_one_digest_without_network(self):
        from unittest.mock import Mock, patch
        from backend.mobster.discussion_targets import external_discussion_key
        cur = Mock()
        key = "https://publisher.example/watch/123?episode=2"
        cur.fetchone.return_value = (key,)
        with patch("urllib.request.urlopen", side_effect=AssertionError("network must not be used")):
            first = external_discussion_key(cur, key)
            alias = external_discussion_key(cur, "https://www.publisher.example/watch/123/?utm_source=test&episode=2#t=12")
        self.assertEqual(first, alias)
        self.assertTrue(first.startswith("indexed:"))
        self.assertEqual(cur.execute.call_args.args[1], (key,))


import os
from backend.mobster.discussion_targets import resolve_discussion, discussion_count
from backend.mobster.comment_service import change_comment, list_comments
from backend.mobster.report_service import submit_report
from backend.mobster.migrations import apply_migrations


@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class DiscussionIntegrationTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        self.db = psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"])
        schema = sql.Identifier("discussion_" + uuid.uuid4().hex)
        self.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        self.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        self.db.commit()

        def clean():
            self.db.rollback()
            self.db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            self.db.commit()
            self.db.close()

        self.addCleanup(clean)
        apply_migrations(self.db)
        self.author, self.viewer = [str(uuid.uuid4()) for _ in range(2)]
        for owner in (self.author,self.viewer):
            self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                            (owner,"u"+owner[:8]))

    def test_native_audio_uses_shared_reactions_comments_and_replies(self):
        from backend.mobster.community_reactions import set_post_like
        from backend.mobster.community_service import shared_post
        audio, root, reply = [str(uuid.uuid4()) for _ in range(3)]
        self.db.execute("""INSERT INTO content_item
            (content_id,creator_account_id,media_type,mime_type,title,visibility,publication_state,
             rights_state,moderation_state,safety_state,availability_state,published_at)
            VALUES (%s,%s,'audio','audio/ogg','test audio','public','published','cleared',
                    'approved','unscanned','available',now())""", (audio,self.author))
        result = set_post_like(self.db,self.viewer,{"postId":audio,"reaction":"like"})
        self.assertEqual(result["likeCount"],1)
        change_comment(self.db,self.viewer,{"action":"create","postId":audio,"commentId":root,"body":"Music comment"})
        change_comment(self.db,self.author,{"action":"create","postId":audio,"parentId":root,"commentId":reply,"body":"Reply"})
        counts = discussion_count(self.db,self.viewer,{"postId":audio})
        self.assertEqual((counts["likeCount"],counts["commentCount"]),(1,2))
        post = shared_post(self.db,self.viewer,audio)
        self.assertTrue(post["liked"])
        self.assertEqual(post["mediaType"],"audio")
        self.assertEqual(list_comments(self.db,self.viewer,audio,parent_id=root)["replyCount"],1)
        self.assertEqual(set_post_like(self.db,self.viewer,{"postId":audio,"reaction":"none"})["likeCount"],0)
        # Use only a dummy owner-scoped key; no provider fetch or public key.
        from unittest.mock import patch
        gif = {"provider":"klipy","id":"fixture-audio-gif"}
        with patch.dict(os.environ, {"MOBSTER_KLIPY_CLIENT_GIF_ENABLED":"0",
                "MOBSTER_KLIPY_DEV_ACCOUNT_ID":self.viewer,
                "MOBSTER_KLIPY_DEV_CLIENT_APP_KEY":"fixture-development"}, clear=True):
            result = change_comment(self.db,self.viewer,{"action":"create","postId":audio,
                "commentId":str(uuid.uuid4()),"parentId":root,"body":"","gif":gif})
            self.assertEqual(result["state"],"pending")
            with self.assertRaisesRegex(ValueError,"GIF source is not available"):
                change_comment(self.db,self.author,{"action":"create","postId":audio,
                    "commentId":str(uuid.uuid4()),"parentId":root,"body":"","gif":gif})


    def test_external_audio_aliases_share_comments_and_public_likes(self):
        from backend.mobster.library_service import change_entry
        url = "https://soundcloud.com/example/track"
        alias = "https://www.soundcloud.com/example/track/"
        first = resolve_discussion(self.db,self.author,{"url":url})
        self.assertEqual(first,resolve_discussion(self.db,self.viewer,{"url":alias}))
        post = first["postId"]
        root = str(uuid.uuid4())
        change_comment(self.db,self.viewer,{"action":"create","postId":post,"commentId":root,"body":"Music comment"})
        change_entry(self.db,self.viewer,"liked",{"action":"put","url":alias,"title":"test audio","publicReaction":True})
        counts = discussion_count(self.db,self.author,{"url":url})
        self.assertEqual((counts["likeCount"],counts["commentCount"]),(1,1))

    def test_music_provider_comments_replies_and_alias_counts(self):
        from backend.mobster.comment_service import change_comment
        from backend.mobster.discussion_targets import resolve_discussion, discussion_count
        from backend.mobster.library_service import change_entry
        for url, alias in (
            ("https://soundcloud.com/example/track", "https://www.soundcloud.com/example/track/"),
            ("https://example.bandcamp.com/track/example", "https://example.bandcamp.com/track/example/"),
            ("https://commons.wikimedia.org/wiki/File:Example_Audio.ogg",
             "https://commons.wikimedia.org/wiki/File%3AExample%20Audio.ogg"),
        ):
            with self.subTest(url=url):
                first = resolve_discussion(self.db,self.author,{"url":url})
                self.assertEqual(first,resolve_discussion(self.db,self.viewer,{"url":alias}))
                post=first["postId"]
                root,reply=str(uuid.uuid4()),str(uuid.uuid4())
                change_comment(self.db,self.viewer,{"action":"create","postId":post,"commentId":root,"body":"Music comment"})
                # Rehearse the existing moderation transition in the disposable
                # database; provider threads must apply the same policy.
                self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(root,))
                change_comment(self.db,self.author,{"action":"create","postId":post,"commentId":reply,
                    "parentId":root,"body":"Reply"})
                self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(reply,))
                change_entry(self.db,self.viewer,"liked",{"action":"put","url":alias,
                    "title":"Synthetic audio metadata","publicReaction":True})
                counts=discussion_count(self.db,self.author,{"url":url})
                self.assertEqual((counts["commentCount"],counts["likeCount"]),(2,1))

    def test_count_never_creates_target_and_excludes_pending_and_inaccessible_replies(self):
        count = lambda who, url="https://youtu.be/abcdefghijk": discussion_count(self.db, who, {"url":url})["commentCount"]
        self.assertEqual(count(self.viewer), 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_discussion_target").fetchone()[0], 0)
        post = resolve_discussion(self.db,self.author,{"url":"https://youtu.be/abcdefghijk"})["postId"]
        root, reply = [str(uuid.uuid4()) for _ in range(2)]
        change_comment(self.db,self.author,{"action":"create","postId":post,"commentId":root,"body":"Root"})
        self.assertEqual(count(self.author),1)
        self.db.execute("UPDATE mobster_post_comment SET state='pending' WHERE comment_id=%s",(root,))
        self.assertEqual(count(self.author),0)
        self.assertEqual(discussion_count(self.db,self.author,{"url":"https://youtu.be/abcdefghijk"})["pendingCommentCount"],1)
        self.assertEqual(discussion_count(self.db,self.viewer,{"url":"https://youtu.be/abcdefghijk"})["pendingCommentCount"],0)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(root,))
        change_comment(self.db,self.viewer,{"action":"create","postId":post,"parentId":root,"commentId":reply,"body":"Reply"})
        self.assertEqual(count(self.viewer),2)
        self.db.execute("UPDATE mobster_post_comment SET state='pending' WHERE comment_id=%s",(reply,))
        self.assertEqual(count(self.viewer),1)
        self.assertEqual(list_comments(self.db,self.viewer,post,parent_id=root)["replyCount"],1)
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(reply,))
        self.assertEqual(count(self.viewer,"https://youtube.com/shorts/abcdefghijk"),2)
        self.assertEqual(list_comments(self.db,self.viewer,post)["commentCount"],2)
        self.db.execute("UPDATE mobster_post_comment SET state='removed' WHERE comment_id=%s",(root,))
        self.assertEqual(count(self.viewer),0)

    def test_global_public_search_result_resolves_without_general_review(self):
        from backend.mobster.video_provider_admission import persist_public_watch
        from backend.mobster.video_index import search_index
        from backend.mobster.video_search import identity
        from backend.mobster.video_safety_review import apply_reviews
        url = "https://public.example.org/watch/123"
        key = identity(url)
        persist_public_watch(self.db, (key, url, url, "public.example.org",
            "Ocean currents", "https://public.example.org/cover.jpg", 180, None, None, None, None))
        rows, _ = search_index(self.db, "ocean currents", 0, 10, public_index=True)
        self.assertEqual([row["url"] for row in rows], [url])
        self.assertEqual(search_index(self.db, "ocean currents", 0, 10, safe_only=True)[0], [])
        self.assertEqual(discussion_count(self.db, self.viewer, {"url": url})["commentCount"], 0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_discussion_target").fetchone()[0], 0)
        first = resolve_discussion(self.db, self.author, {"url": url})
        alias = resolve_discussion(self.db, self.viewer, {"url": url + "/?utm_campaign=test"})
        self.assertEqual(first, alias)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_discussion_target").fetchone()[0], 1)
        timestamp = self.db.execute("SELECT observed_at FROM mobster_video_search_document WHERE canonical_key=%s",
                                    (key,)).fetchone()[0]
        apply_reviews(self.db, [dict(canonical_key=key, observed_at=timestamp.isoformat(),
                                    classification='blocked')], source='test')
        self.assertEqual(search_index(self.db, "ocean currents", 0, 10, public_index=True)[0], [])
        with self.assertRaises(ValueError):
            resolve_discussion(self.db, self.viewer, {"url": url})
        with self.assertRaises(ValueError):
            discussion_count(self.db, self.viewer, {"url": url})

    def test_explicit_public_video_likes_count_once_across_aliases_and_private_stays_private(self):
        from backend.mobster.library_service import change_entry, reaction_state
        url = "https://youtu.be/abcdefghijk"
        alias = "https://youtube.com/shorts/abcdefghijk"
        def update(who, kind, u, action="put", public=True):
            payload = {"action":action,"url":u}
            if action == "put":
                payload["title"] = "Video"
            if public:
                payload["publicReaction"] = True
            return change_entry(self.db,who,kind,payload)
        count = lambda who: discussion_count(self.db,who,{"url":alias})["likeCount"]
        # An old library like remains private, even to a viewer of the same video.
        update(self.author,"liked",url,public=False)
        self.assertEqual(count(self.viewer),0)
        self.assertFalse(reaction_state(self.db,self.author,url,public_reaction=True)["liked"])
        update(self.viewer,"liked",url)
        update(self.viewer,"liked",alias)
        self.assertEqual(count(self.author),1)
        self.assertTrue(reaction_state(self.db,self.viewer,url,public_reaction=True)["liked"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_entry WHERE public_reaction_key IS NOT NULL").fetchone()[0],1)
        update(self.viewer,"disliked",url)
        self.assertEqual(count(self.author),0)
        self.assertTrue(reaction_state(self.db,self.viewer,alias,public_reaction=True)["disliked"])
        update(self.viewer,"liked",alias)
        self.assertEqual(count(self.author),1)
        update(self.viewer,"liked",url,action="remove")
        self.assertEqual(count(self.author),0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_discussion_target").fetchone()[0],0)
        self.assertTrue(reaction_state(self.db,self.author,url)["liked"])

    def test_external_discussion_uses_shared_comment_and_report_tables(self):
        first = resolve_discussion(self.db,self.author,{"url":"https://youtu.be/abcdefghijk"})
        second = resolve_discussion(self.db,self.viewer,{"url":"https://youtube.com/shorts/abcdefghijk"})
        self.assertEqual(first, second)
        post = first["postId"]
        comment = str(uuid.uuid4())
        change_comment(self.db,self.author,{"action":"create","postId":post,
                       "commentId":comment,"body":"Hello"})
        self.assertEqual(list_comments(self.db,self.viewer,post)["items"][0]["commentId"],comment)
        result = change_comment(self.db,self.viewer,{"action":"like","postId":post,
                                "commentId":comment,"liked":True})
        self.assertEqual(result["likeCount"],1)
        self.assertTrue(submit_report(self.db,self.viewer,{"postId":post,"commentId":comment,"reason":"spam"})["accepted"])
        with self.assertRaises(ValueError):
            submit_report(self.db,self.viewer,{"postId":post,"reason":"spam"})
        self.assertEqual(self.db.execute("SELECT count(*) FROM content_item").fetchone()[0],0)


class DiscussionCountUnitTests(unittest.TestCase):
    def test_absent_canonical_target_returns_zero_without_writes(self):
        from unittest.mock import MagicMock
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect = [(1,), (0,), None]
        owner = str(uuid.uuid4())
        self.assertEqual(discussion_count(conn, owner, {"url":"https://youtube.com/shorts/abcdefghijk"}),
                         {"commentCount":0,"pendingCommentCount":0,"likeCount":0,"discussionId":None,"externalKey":"youtube:abcdefghijk"})
        self.assertEqual(cur.execute.call_count,3)
        self.assertTrue(all(call.args[0].strip().startswith("SELECT ") for call in cur.execute.call_args_list))
        self.assertEqual(cur.execute.call_args.args[1],("youtube:abcdefghijk",))

    def test_existing_target_counts_only_viewer_visible_approved_rows(self):
        from unittest.mock import MagicMock
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        owner, target = str(uuid.uuid4()), str(uuid.uuid4())
        cur.fetchone.side_effect = [(1,), (4,), (target,), (3,1)]
        self.assertEqual(discussion_count(conn,owner,{"url":"https://youtu.be/abcdefghijk"}),
                         {"commentCount":3,"pendingCommentCount":1,"likeCount":4,"discussionId":target,"externalKey":"youtube:abcdefghijk"})
        sql, args = cur.execute.call_args.args
        self.assertEqual(args, (target, owner, owner, owner, owner,target,owner,owner,owner,owner,owner))
        self.assertIn("m.state='approved'",sql)
        self.assertIn("r.state='approved'",sql)
        self.assertIn("r.parent_id IS NULL",sql)
        self.assertIn("account_block",sql)

    def test_inactive_owner_and_invalid_identity_fail_closed(self):
        from unittest.mock import MagicMock
        owner = str(uuid.uuid4())
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = None
        with self.assertRaises(PermissionError):
            discussion_count(conn,owner,{"url":"https://youtu.be/abcdefghijk"})
        with self.assertRaises(ValueError):
            discussion_count(conn,owner,{"url":"https://youtu.be/abcdefghijk","accountId":owner})

    def test_count_expression_on_relational_fixture(self):
        # Portable SQL fixture checks the exact count predicate without a live server.
        import sqlite3
        from backend.mobster.comment_service import public_comment_count_sql, owner_pending_comment_count_sql
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE fluxhub_account(account_id TEXT, account_status TEXT);
            CREATE TABLE account_block(blocker_account_id TEXT,blocked_account_id TEXT);
            CREATE TABLE mobster_post_comment(comment_id TEXT,post_id TEXT,parent_id TEXT,author_id TEXT,state TEXT);
            INSERT INTO fluxhub_account VALUES ('owner','active'),('a','active'),('b','active'),('dead','disabled');
            INSERT INTO mobster_post_comment VALUES
                ('root','post',NULL,'a','approved'),
                ('reply','post','root','b','approved'),
                ('pending','post',NULL,'owner','pending'),
                ('other-pending','post',NULL,'a','pending'),
                ('pending-child','post','root','owner','pending'),
                ('pending-orphan','post','hidden','owner','pending'),
                ('hidden','post',NULL,'a','removed'),
                ('orphan','post','hidden','b','approved'),
                ('disabled','post',NULL,'dead','approved'),
                ('other','another',NULL,'a','approved');
        """)
        sql="SELECT "+public_comment_count_sql("%s").replace("%s","?")
        params=("post","owner","owner","owner","owner")
        self.assertEqual(db.execute(sql,params).fetchone()[0],2)
        pending="SELECT "+owner_pending_comment_count_sql("%s").replace("%s","?")
        self.assertEqual(db.execute(pending, ("post","owner","owner","owner","owner","owner")).fetchone()[0],2)
        self.assertEqual(db.execute(pending, ("post","b","b","b","b","b")).fetchone()[0],0)
        db.execute("INSERT INTO account_block VALUES ('owner','a')")
        self.assertEqual(db.execute(pending, ("post","owner","owner","owner","owner","owner")).fetchone()[0],1)
        self.assertEqual(db.execute(sql,params).fetchone()[0],0)
