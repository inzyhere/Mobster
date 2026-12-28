import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.report_service import submit_report, withdraw_post, review_report, delete_owned_content
from backend.mobster.feed_repository import ModeratorAccessDenied

OWNER="11111111-1111-4111-8111-111111111111"
OTHER="22222222-2222-4222-8222-222222222222"
POST="33333333-3333-4333-8333-333333333333"
REPORT="44444444-4444-4444-8444-444444444444"

class ReportTests(unittest.TestCase):
    def setUp(self):
        self.conn=MagicMock()
        self.cur=self.conn.cursor.return_value.__enter__.return_value

    @patch("backend.mobster.report_service._eligible",return_value=OTHER)
    def test_report_does_not_remove_content(self,eligible):
        self.assertTrue(submit_report(self.conn,OWNER,{"postId":POST,"reason":"spam"})["accepted"])
        self.assertEqual(self.cur.execute.call_count,1)
        self.assertIn("ON CONFLICT DO NOTHING",self.cur.execute.call_args.args[0])

    @patch("backend.mobster.report_service._eligible",return_value=OWNER)
    def test_self_report_rejected(self,eligible):
        with self.assertRaises(ValueError):
            submit_report(self.conn,OWNER,{"postId":POST,"reason":"spam"})

    def test_withdraw_owner_scoped(self):
        self.cur.fetchone.return_value=None
        with self.assertRaises(ValueError):
            withdraw_post(self.conn,OWNER,{"postId":POST})
        self.assertEqual(self.cur.execute.call_args.args[1],(POST,OWNER))

    def test_delete_asset_owner_scope_and_retry(self):
        self.cur.fetchone.return_value=None
        with self.assertRaisesRegex(ValueError,"asset unavailable"):
            delete_owned_content(self.conn,OTHER,{"assetId":POST})
        self.assertEqual(self.cur.execute.call_args.args[1],(POST,OTHER))
        self.cur.fetchone.side_effect=[(None,),(False,False)]
        self.assertEqual(delete_owned_content(self.conn,OWNER,{"assetId":POST}),
                         {"assetId":POST,"deleted":True})
        self.assertIn("deleted_at=COALESCE",self.cur.execute.call_args.args[0])
        self.cur.fetchone.side_effect=[("already deleted",)]
        self.assertTrue(delete_owned_content(self.conn,OWNER,{"assetId":POST})["deleted"])

    def test_active_upload_or_avatar_cannot_be_deleted(self):
        for active in [(True,False),(False,True)]:
            self.cur.fetchone.side_effect=[(None,),active]
            with self.assertRaises(ValueError):
                delete_owned_content(self.conn,OWNER,{"assetId":POST})

    def test_moderation_requires_permission(self):
        self.cur.fetchone.return_value=None
        with self.assertRaises(ModeratorAccessDenied):
            review_report(self.conn,OWNER,{"reportId":REPORT,"decision":"removed"})

    def test_reporter_cannot_review_own_report(self):
        self.cur.fetchone.side_effect=[(1,),(OWNER,POST,None,"pending",OTHER)]
        with self.assertRaises(ModeratorAccessDenied):
            review_report(self.conn,OWNER,{"reportId":REPORT,"decision":"removed"})

    def test_withdraw_updates_feed_projection(self):
        self.cur.fetchone.return_value=("published",)
        self.assertTrue(withdraw_post(self.conn,OWNER,{"postId":POST})["withdrawn"])
        self.assertIn("UPDATE content_item",self.cur.execute.call_args.args[0])

    @patch("backend.mobster.report_service._eligible",side_effect=ValueError("not social"))
    def test_public_catalogue_report_uses_same_queue(self,eligible):
        self.cur.fetchone.return_value=(OTHER,)
        self.assertTrue(submit_report(self.conn,OWNER,{"postId":POST,"reason":"rights"})["accepted"])
        self.assertIn("source_type='catalogue_asset'",self.cur.execute.call_args_list[0].args[0])
        self.assertIn("INSERT INTO mobster_content_report",self.cur.execute.call_args.args[0])

    @patch("backend.mobster.report_service._eligible",side_effect=ValueError("not social"))
    def test_unavailable_catalogue_not_reported(self,eligible):
        self.cur.fetchone.return_value=None
        with self.assertRaises(ValueError):
            submit_report(self.conn,OWNER,{"postId":POST,"reason":"rights"})
        self.assertEqual(self.cur.execute.call_count,1)

    def test_catalogue_withdrawal_owner_scoped(self):
        self.cur.fetchone.return_value=(POST,)
        self.assertTrue(withdraw_post(self.conn,OWNER,{"assetId":POST})["withdrawn"])
        self.assertIn("source_type='catalogue_asset'",self.cur.execute.call_args.args[0])
        self.assertEqual(self.cur.execute.call_args.args[1],(POST,OWNER))
