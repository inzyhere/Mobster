import os
import unittest
import uuid
from unittest.mock import MagicMock

from backend.mobster.social_text import normalize_tag, tagged_content, hashtag_suggestions, mention_policy
from backend.mobster.migrations import apply_migrations
from backend.mobster.notification_service import inbox


class SocialTextContracts(unittest.TestCase):
    def test_normalization_and_invalid_tokens(self):
        self.assertEqual(normalize_tag("#PYTHON"),"python")
        self.assertEqual(normalize_tag("#Ｖｉｄｅｏ"),"video")
        self.assertEqual(normalize_tag("#हिंदी"),"हिंदी")
        for value in ("", "#", "#_", "two words", "tag/other", "a"*65, "a@b", None, "https://a.com"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_tag(value)

    def test_bound_query_parameters(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        owner=str(uuid.uuid4())
        self.assertEqual(tagged_content(db,owner,"#topic"),{"items":[],"nextCursor":None})
        sql,args=cur.execute.call_args.args
        self.assertEqual(sql.count("%s"),len(args))
        self.assertIn("mobster_audience",sql)
        self.assertIn("mobster_social_hashtags",sql)
        self.assertEqual(hashtag_suggestions(db,owner,"to"),{"items":[]})
        sql,args=cur.execute.call_args.args
        self.assertEqual(sql.count("%s"),len(args))
        self.assertIn("LIMIT 200",sql)
        with self.assertRaises(ValueError):
            tagged_content(db,owner,"test",cursor="bad")

    def test_policy_input(self):
        db=MagicMock()
        owner=str(uuid.uuid4())
        for payload in ({"policy":"invalid"},{"policy":[]},{"policy":"none","accountId":owner}):
            with self.assertRaises(ValueError):
                mention_policy(db,owner,payload)


@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"),"requires disposable PostgreSQL")
class SocialTextPostgres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg import sql
        cls.db=psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"])
        schema=sql.Identifier("social_text_"+uuid.uuid4().hex)
        cls.db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        cls.db.execute(sql.SQL("SET search_path TO {}").format(schema))
        cls.db.commit()
        def cleanup():
            cls.db.rollback()
            cls.db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            cls.db.commit()
            cls.db.close()
        cls.addClassCleanup(cleanup)
        apply_migrations(cls.db)
    def setUp(self):
        self.addCleanup(self.db.rollback)
        self.actor,self.target,self.outsider=[str(uuid.uuid4()) for _ in range(3)]
        for ident,handle in [(self.actor,"social_actor"),(self.target,"social_target"),(self.outsider,"social_other")]:
            self.db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",(ident,handle))
    def post(self, body, creator=None):
        cid=str(uuid.uuid4())
        owner=creator or self.actor
        self.db.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title,body_text,
               visibility,publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
               VALUES(%s,%s,'social_post','text','Text',%s,'public','published','cleared','approved','clean','available',now())""",
               (cid,owner,body))
        self.db.execute("INSERT INTO social_post(post_id,creator_account_id,post_type,body_text,visibility) VALUES(%s,%s,'text',%s,'public')",(cid,owner,body))
        return cid
    def test_exact_tags_and_visibility(self):
        got=self.db.execute("SELECT mobster_social_hashtags(%s)",("Hi #Python #PYTHON #हिंदी #pythonista https://example.com/#ghost #Ｖｉｄｅｏ",)).fetchone()[0]
        self.assertEqual(set(got),{"python","हिंदी","pythonista","video"})
        first=self.post("first #Python #हिंदी");second=self.post("second #python")
        self.post("only #pythonista")
        page=tagged_content(self.db,self.target,"#PYTHON",limit=1)
        self.assertEqual(len(page["items"]),1)
        self.assertTrue(page["nextCursor"])
        tail=tagged_content(self.db,self.target,"python",limit=1,cursor=page["nextCursor"])
        self.assertEqual({page["items"][0]["postId"],tail["items"][0]["postId"]},{first,second})
        self.assertIn("python",[r["tag"] for r in hashtag_suggestions(self.db,self.target,"py")["items"]])
        self.db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')",(self.actor,))
        self.assertEqual(tagged_content(self.db,self.target,"python")["items"],[])
        self.assertEqual(hashtag_suggestions(self.db,self.target,"py")["items"],[])
        self.assertEqual(len(tagged_content(self.db,self.actor,"python")["items"]),2)
        self.db.execute("UPDATE mobster_account_privacy SET account_mode='public' WHERE account_id=%s",(self.actor,))
        self.db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",(self.actor,self.target))
        self.assertEqual(tagged_content(self.db,self.target,"python")["items"],[])
        self.db.execute("UPDATE content_item SET deleted_at=now() WHERE content_id=%s",(first,))
        self.assertEqual([r["postId"] for r in tagged_content(self.db,self.actor,"python")["items"]],[second])
    def test_catalogue_and_mentions_policy(self):
        mention_policy(self.db,self.target,{"policy":"none"})
        self.post("Hello @social_target")
        self.assertFalse([r for r in inbox(self.db,self.target)["items"] if r["kind"]=="post_mention"])
        mention_policy(self.db,self.target,{"policy":"everyone"})
        cid=self.post("Hello @social_target https://example.com/@social_other #topic")
        self.assertTrue(any(r["postId"]==cid and r["kind"]=="post_mention" for r in inbox(self.db,self.target)["items"]))
        self.assertFalse(any(r["kind"]=="post_mention" for r in inbox(self.db,self.outsider)["items"]))
        asset=str(uuid.uuid4())
        self.db.execute("""INSERT INTO content_item(content_id,creator_account_id,media_type,mime_type,title,
          visibility,publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
          VALUES(%s,%s,'video','video/mp4','Title #topic @social_target','public','published','cleared','approved','unscanned','available',now())""",(asset,self.actor))
        self.assertEqual({r["postId"] for r in tagged_content(self.db,self.target,"topic")["items"]},{cid,asset})
        self.assertTrue(any(r["postId"]==asset and r["kind"]=="post_mention" for r in inbox(self.db,self.target)["items"]))
        mention_policy(self.db,self.target,{"policy":"following"})
        self.assertFalse(any(r["kind"]=="post_mention" for r in inbox(self.db,self.target)["items"]))
        self.db.execute("INSERT INTO account_follow(follower_account_id,followed_account_id) VALUES(%s,%s)",(self.target,self.actor))
        self.assertTrue(any(r["postId"]==asset and r["kind"]=="post_mention" for r in inbox(self.db,self.target)["items"]))
    def test_external_discussion_mention(self):
        discussion,comment=[str(uuid.uuid4()) for _ in range(2)]
        self.db.execute("INSERT INTO mobster_discussion_target(target_id,external_key) VALUES(%s,'youtube:abcdefghijk')",(discussion,))
        self.db.execute("INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,state) VALUES(%s,%s,%s,'@social_target x@social_other ftp://example.com/@social_other','approved')",(comment,discussion,self.actor))
        items=inbox(self.db,self.target)["items"]
        self.assertTrue(any(r["commentId"]==comment and r["postId"]==discussion and r["kind"]=="comment_mention" for r in items))
        self.assertFalse(any(r["kind"]=="comment_mention" for r in inbox(self.db,self.outsider)["items"]))
