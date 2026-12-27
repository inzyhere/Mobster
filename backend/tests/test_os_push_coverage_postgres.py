"""Disposable database rehearsal, with dummy device registrations and no FCM network."""
import hashlib
import os
import unittest
import uuid
from backend.mobster.migrations import apply_migrations
from backend.mobster.push_devices import register, registration_status
from backend.mobster.relationship_service import set_follow
from backend.mobster.community_reactions import set_post_like
from backend.mobster.comment_service import change_comment
from backend.mobster.discussion_targets import resolve_discussion
from backend.mobster.notification_service import notification_detail, share_public_post
from backend.mobster.publication_notifications import drain_publication_notices
from backend.mobster.push_outbox import claim, authorized_token, finish

@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class OsPushCoverage(unittest.TestCase):
    def test_publication_external_threads_and_push_outbox(self):
        import psycopg
        from psycopg import sql
        db = psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"])
        schema = sql.Identifier("push_" + uuid.uuid4().hex)
        db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        db.execute(sql.SQL("SET search_path TO {}").format(schema))
        db.commit()
        try:
            apply_migrations(db)
            author, viewer, mentioned = [str(uuid.uuid4()) for _ in range(3)]
            accounts = [(author, "push_author"), (viewer, "push_viewer"), (mentioned, "push_mentioned")]
            for account, name in accounts:
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)", (account,name))
                session, family = str(uuid.uuid4()), str(uuid.uuid4())
                bearer = ("fixture-" + session + "-access")
                digest = hashlib.sha256(bearer.encode()).digest()
                db.execute("""INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,access_expires_at)
                    VALUES(%s,%s,%s,now()+interval '1 hour')""",(session,account,digest))
                db.execute("""INSERT INTO fluxhub_auth_refresh_token(token_sha256,session_id,family_id,expires_at)
                    VALUES(%s,%s,%s,now()+interval '1 day')""",(hashlib.sha256((bearer+'-refresh').encode()).digest(),session,family))
                self.assertTrue(register(db,account,bearer,{"action":"register","token":"fixture-"+session})["registered"])
                self.assertTrue(registration_status(db,account,bearer)["registered"])
            set_follow(db,viewer,{"targetId":author,"following":True})
            set_follow(db,mentioned,{"targetId":viewer,"following":True})
            audio,image,video,private = [str(uuid.uuid4()) for _ in range(4)]
            for content,kind,mime,visibility in ((audio,"audio","audio/ogg","public"),
                     (image,"image","image/png","public"),(video,"video","video/mp4","public"),
                     (private,"image","image/png","private")):
                db.execute("""INSERT INTO content_item(content_id,creator_account_id,media_type,mime_type,title,
                    visibility,publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
                    VALUES(%s,%s,%s,%s,'Fixture content',%s,'published','cleared','approved','unscanned','available',now())""",
                    (content,author,kind,mime,visibility))
            self.assertEqual({str(r[0]) for r in db.execute("SELECT content_id FROM mobster_publication_notice_job").fetchall()},
                             {audio,image,video})
            db.execute("UPDATE account_follow SET created_at=now()-interval '4 minutes'")
            db.execute("UPDATE mobster_publication_notice_job SET admitted_at=now()-interval '3 minutes'")
            # Keep the disposable connection open while exercising the actual
            # drain implementation and its transaction boundary.
            class Borrowed:
                def __getattr__(self,name): return getattr(db,name)
                def close(self): pass
            db.commit()
            from backend.mobster.notification_relay import NotificationRelay
            self.assertEqual(NotificationRelay(Borrowed,env={})._pending_delay(),5.0)
            for _ in range(3): self.assertEqual(drain_publication_notices(Borrowed),1)
            self.assertIsNone(NotificationRelay(Borrowed,env={})._pending_delay())
            set_post_like(db,viewer,{"postId":audio,"reaction":"like"})
            root,reply,external_root,external_reply = [str(uuid.uuid4()) for _ in range(4)]
            change_comment(db,viewer,{"action":"create","postId":audio,"commentId":root,
                 "body":"Comment @push_mentioned"})
            change_comment(db,author,{"action":"create","postId":audio,"commentId":reply,
                 "parentId":root,"body":"Reply"})
            share_public_post(db,viewer,{"postId":audio,"username":"push_mentioned"})
            external=resolve_discussion(db,viewer,{"url":"https://soundcloud.com/example/track"})["postId"]
            change_comment(db,viewer,{"action":"create","postId":external,"commentId":external_root,
                "body":"External comment @push_mentioned"})
            change_comment(db,author,{"action":"create","postId":external,"commentId":external_reply,
                "parentId":external_root,"body":"External reply"})
            change_comment(db,author,{"action":"like","postId":external,"commentId":external_root,"liked":True})
            notice = db.execute("""SELECT notification_id FROM mobster_notification
                WHERE comment_id=%s AND kind='comment_reply' AND recipient_id=%s""",(external_reply,viewer)).fetchone()
            self.assertIsNotNone(notice)
            detail = notification_detail(db,viewer,str(notice[0]))["item"]
            self.assertTrue(detail["externalDiscussion"])
            self.assertEqual(detail["postId"],external)
            self.assertEqual(detail["commentPreview"],"External reply")
            self.assertIsNone(notification_detail(db,mentioned,str(notice[0]))["item"])
            kinds = {r[0] for r in db.execute("""SELECT n.kind FROM mobster_notification n JOIN mobster_push_outbox q
                    ON q.notification_id=n.notification_id WHERE q.outcome IS NULL""").fetchall()}
            self.assertTrue({"new_follower","creator_publication","post_like","post_comment","comment_reply",
                             "comment_mention","comment_like","post_share","shared_with_you"} <= kinds)
            self.assertEqual({str(r[0]) for r in db.execute("""SELECT post_id FROM mobster_notification
                  WHERE kind='creator_publication' AND recipient_id=%s""",(viewer,)).fetchall()}, {audio,image,video})
            # Lease/authorize every actual queued notice against the same inbox
            # visibility gate that production dispatch uses.
            db.commit()
            delivered=0
            while True:
                job=claim(db)
                if job is None: break
                token=authorized_token(db,job)
                self.assertTrue(token and token.startswith("fixture-"))
                self.assertTrue(finish(db,job,"accepted"))
                delivered+=1
                db.commit()
            self.assertGreaterEqual(delivered,9)
            db.execute("INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(%s,%s)",(viewer,author))
            self.assertIsNone(notification_detail(db,viewer,str(notice[0]))["item"])
        finally:
            db.rollback()
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
            db.commit()
            db.close()
