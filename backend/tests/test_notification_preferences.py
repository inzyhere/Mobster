import unittest
from unittest.mock import MagicMock
from backend.mobster.notification_preferences import preferences,change_preferences,DEFAULTS
from backend.mobster.notification_service import _VISIBLE_INBOX

OWNER="10000000-0000-4000-8000-000000000001"

class NotificationPreferenceTests(unittest.TestCase):
    def test_all_categories_enabled_without_database_preferences(self):
        db=MagicMock()
        self.assertTrue(all(DEFAULTS.values()))
        self.assertEqual(preferences(db,OWNER),DEFAULTS)
        self.assertEqual(change_preferences(db,OWNER,{"likes":False,"pushEnabled":False}),DEFAULTS)
        db.cursor.assert_not_called()

    def test_invalid_legacy_payload_rejected(self):
        for payload in ({},{"likes":1},{"likes":"false"},{"accountId":OWNER},{"likes":None},["likes"]):
            with self.assertRaises(ValueError):
                change_preferences(MagicMock(),OWNER,payload)

    def test_inbox_not_filtered_by_legacy_preferences(self):
        self.assertNotIn("mobster_notification_preference",_VISIBLE_INBOX)
        self.assertIn("account_block",_VISIBLE_INBOX)
