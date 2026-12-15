import unittest
from unittest.mock import MagicMock
from backend.mobster.notification_preferences import preferences, change_preferences, DEFAULTS
from backend.mobster.notification_service import _VISIBLE_INBOX

OWNER="10000000-0000-4000-8000-000000000001"

class NotificationPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.db=MagicMock()
        self.cur=self.db.cursor.return_value.__enter__.return_value

    def test_defaults_preserve_inbox_and_disable_push(self):
        self.cur.fetchone.return_value=None
        self.assertEqual(preferences(self.db,OWNER),DEFAULTS)
        self.assertFalse(DEFAULTS["pushEnabled"])

    def test_partial_update_does_not_overwrite_other_device_fields(self):
        self.cur.fetchone.return_value=(False,True,True,True,False,True)
        result=change_preferences(self.db,OWNER,{"likes":False})
        sql,params=self.cur.execute.call_args_list[0].args
        self.assertIn("DO UPDATE SET likes=EXCLUDED.likes",sql)
        self.assertNotIn("comments=",sql)
        self.assertEqual(params,(OWNER,False))
        self.assertFalse(result["likes"])
        self.assertTrue(result["comments"])
        self.db.commit.assert_not_called()

    def test_invalid_fields_and_values_rejected_before_write(self):
        for payload in ({},{"likes":1},{"likes":"false"},{"accountId":OWNER},
                        {"likes":None},["likes"]):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    change_preferences(self.db,OWNER,payload)
        self.db.cursor.assert_not_called()

    def test_inbox_and_summary_share_category_filter(self):
        for kind,column in (("post_like","likes"),("comment_like","comment_likes"),("post_comment","comments"),
                            ("comment_reply","replies"),("new_follower","followers")):
            self.assertIn("WHEN '"+kind+"' THEN COALESCE(pref."+column+",true)",_VISIBLE_INBOX)
