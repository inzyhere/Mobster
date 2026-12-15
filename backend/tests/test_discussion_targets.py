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
        self.assertIn("mobster_general_video_search_document", cur.execute.call_args.args[0])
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


import os
from backend.mobster.discussion_targets import resolve_discussion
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

    def test_external_discussion_uses_shared_comment_and_report_tables(self):
        first = resolve_discussion(self.db,self.author,{"url":"https://youtu.be/abcdefghijk"})
        second = resolve_discussion(self.db,self.viewer,{"url":"https://youtube.com/shorts/abcdefghijk"})
        self.assertEqual(first, second)
        post = first["postId"]
        comment = str(uuid.uuid4())
        change_comment(self.db,self.author,{"action":"create","postId":post,
                       "commentId":comment,"body":"Hello"})
        self.assertFalse(list_comments(self.db,self.viewer,post)["items"])
        self.db.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s",(comment,))
        self.assertEqual(list_comments(self.db,self.viewer,post)["items"][0]["commentId"],comment)
        result = change_comment(self.db,self.viewer,{"action":"like","postId":post,
                                "commentId":comment,"liked":True})
        self.assertEqual(result["likeCount"],1)
        self.assertTrue(submit_report(self.db,self.viewer,{"postId":post,"commentId":comment,"reason":"spam"})["accepted"])
        with self.assertRaises(ValueError):
            submit_report(self.db,self.viewer,{"postId":post,"reason":"spam"})
        self.assertEqual(self.db.execute("SELECT count(*) FROM content_item").fetchone()[0],0)
