import unittest
from pathlib import Path
from backend.mobster.notification_service import _VISIBLE_INBOX
from backend.mobster.notification_preferences import DEFAULTS

SQL=(Path(__file__).resolve().parents[1]/"migrations"/"084_comment_like_notifications.sql").read_text()

class CommentLikeNotificationContract(unittest.TestCase):
    def test_shared_visibility(self):
        self.assertIn("mobster_comment_like_visible(n.comment_id,n.recipient_id,n.actor_id)",_VISIBLE_INBOX)
        self.assertIn("mobster_comment_like_visible(v_comment,v_owner,v_actor)",SQL)
    def test_one_notice_per_comment_and_no_backfill(self):
        self.assertIn("ON mobster_notification(recipient_id,actor_id,kind,comment_id)",SQL)
        self.assertIn("ON CONFLICT DO NOTHING",SQL)
        self.assertIn("AFTER INSERT OR DELETE ON mobster_comment_like",SQL)
        self.assertIn("v_owner=v_actor",SQL)
    def test_push_and_preference_integration(self):
        self.assertTrue(DEFAULTS["commentLikes"])
        self.assertIn("WHEN 'comment_like' THEN p.comment_likes",SQL)
        self.assertIn("WHEN 'comment_like' THEN NEW.comment_likes",SQL)
        self.assertIn("COALESCE(pref.comment_likes,true)",_VISIBLE_INBOX)
