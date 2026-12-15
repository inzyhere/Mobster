import unittest
from unittest.mock import MagicMock,patch
from backend.mobster.live_notifications import drain_live_notices,BATCH_SIZE
from backend.mobster.notification_service import _VISIBLE_INBOX
from backend.mobster.push_outbox import authorized_token,Job

class LiveNoticeTests(unittest.TestCase):
    @patch("backend.mobster.live_notifications.viewer_access_enabled",return_value=False)
    def test_disabled_room_never_fans_out(self,gate):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=("room","stamp",None)
        self.assertEqual(drain_live_notices(lambda:db),1)
        cur.fetchall.assert_not_called()
        self.assertIn("completed_at",cur.execute.call_args.args[0])

    @patch("backend.mobster.live_notifications.viewer_access_enabled",return_value=True)
    def test_bounded_live_page(self,gate):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[("room","stamp",None),("actor",)]
        cur.fetchall.return_value=[(str(i),) for i in range(BATCH_SIZE)]
        self.assertEqual(drain_live_notices(lambda:db),1)
        self.assertEqual(cur.execute.call_args.args[1],(str(BATCH_SIZE-1),"room"))
        self.assertTrue(any("mobster_live_notice_visible" in call.args[0] for call in cur.execute.call_args_list))
        db.commit.assert_called_once()

    @patch("backend.mobster.push_outbox.viewer_access_enabled",return_value=False)
    def test_queued_push_respects_current_rollout(self,gate):
        db=MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value=("token","room")
        self.assertIsNone(authorized_token(db,Job("notice","binding","owner","lease",1)))

    def test_visibility_rechecked(self):
        self.assertIn("mobster_live_notice_visible(n.room_id,n.recipient_id,n.actor_id)",_VISIBLE_INBOX)
