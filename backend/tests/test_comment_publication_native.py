"""Immediate text publication in a disposable real PostgreSQL database."""
from tempfile import TemporaryDirectory
import os
import unittest
import uuid

from backend.tests.native_postgres import NativePostgres, native_available
from backend.mobster.comment_service import change_comment, list_comments
from backend.mobster.feed_repository import PostgresFeedRepository
from backend.mobster.migrations import apply_migrations
from backend.mobster.report_service import submit_report, review_report


def uid():
    return str(uuid.uuid4())


@unittest.skipUnless(native_available(), "requires disposable native PostgreSQL")
class CommentPublicationNative(unittest.TestCase):
    def test_text_comments_replies_report_removal_and_receipt(self):
        import psycopg
        with TemporaryDirectory() as tmp:
            pg = NativePostgres(tmp)
            try:
                with psycopg.connect(pg.get_uri()) as db:
                    apply_migrations(db)
                    author, viewer, moderator = uid(), uid(), uid()
                    for account in (author, viewer, moderator):
                        db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES(%s,%s)",
                                   (account,"u"+account[:8]))
                    db.execute("INSERT INTO fluxhub_moderator(account_id,can_review_content) VALUES(%s,true)", (moderator,))
                    repo = PostgresFeedRepository(db,os.urandom(32))
                    post = repo.create_social_post(author,idempotency_key=uid(),post_type="text",body="Test post")["postId"]
                    root,reply,legacy = uid(),uid(),uid()
                    payload = dict(action="create",postId=post,commentId=root,body="Hello")
                    self.assertEqual(change_comment(db,viewer,payload)["state"],"approved")
                    self.assertEqual(change_comment(db,viewer,payload)["state"],"approved")
                    self.assertEqual(list_comments(db,author,post)["items"][0]["commentId"],root)
                    rp = dict(action="create",postId=post,commentId=reply,parentId=root,body="Thanks")
                    self.assertEqual(change_comment(db,author,rp)["state"],"approved")
                    self.assertEqual(change_comment(db,author,rp)["state"],"approved")
                    self.assertEqual(list_comments(db,viewer,post)["items"][0]["replyCount"],1)
                    self.assertEqual(list_comments(db,viewer,post,parent_id=root)["items"][0]["commentId"],reply)
                    self.assertEqual(list_comments(db,viewer,post)["commentCount"],2)
                    self.assertEqual(db.execute("SELECT count(*) FROM mobster_notification WHERE comment_id=%s AND kind='post_comment'",(root,)).fetchone()[0],1)
                    self.assertEqual(db.execute("SELECT count(*) FROM mobster_notification WHERE comment_id=%s AND kind='comment_reply'",(reply,)).fetchone()[0],1)
                    # Existing pending rows must not be exposed by duplicate requests.
                    db.execute("INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,state) VALUES(%s,%s,%s,'Legacy','pending')",(legacy,post,viewer))
                    self.assertEqual(change_comment(db,viewer,dict(payload,commentId=legacy,body="Legacy"))["state"],"pending")
                    self.assertNotIn(legacy,{x["commentId"] for x in list_comments(db,author,post)["items"]})
                    with self.assertRaisesRegex(ValueError,"reply parent unavailable|parent unavailable|reply target unavailable"):
                        change_comment(db,author,dict(rp,commentId=uid(),parentId=legacy))
                    self.assertTrue(submit_report(db,viewer,dict(postId=post,commentId=reply,reason="spam"))["accepted"])
                    report_id=str(db.execute("SELECT report_id FROM mobster_content_report WHERE comment_id=%s",(reply,)).fetchone()[0])
                    self.assertEqual(review_report(db,moderator,dict(reportId=report_id,decision="removed"))["state"],"removed")
                    self.assertEqual(list_comments(db,viewer,post)["items"][0]["replyCount"],0)
                    with self.assertRaisesRegex(ValueError,"submission unavailable"):
                        change_comment(db,author,rp)
                    self.assertEqual(db.execute("SELECT state FROM mobster_post_comment WHERE comment_id=%s",(reply,)).fetchone()[0],"removed")
            finally:
                pg.cleanup()
