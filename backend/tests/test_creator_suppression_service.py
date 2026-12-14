import unittest
from unittest.mock import MagicMock

from backend.mobster import creator_suppression_service as suppression

OWNER = "11111111-1111-4111-8111-111111111111"


class CreatorSuppressionTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value

    def test_read_is_scoped_to_authenticated_owner(self):
        self.cursor.fetchall.return_value = [("youtube:creator",)]
        self.assertEqual(suppression.get_suppressions(self.connection, OWNER),
                         {"keys": ["youtube:creator"]})
        self.assertEqual(self.cursor.execute.call_args.args[1], (OWNER,))

    def test_union_is_idempotent_and_never_removes_other_device_choices(self):
        self.cursor.fetchone.return_value = (OWNER,)
        self.cursor.fetchall.return_value = [("youtube:old",)]
        result = suppression.add_suppressions(self.connection, OWNER,
            {"keys": [" YouTube: NEW ", "youtube:new", "youtube:old"]})
        self.assertEqual(result, {"keys": ["youtube:new", "youtube:old"]})
        self.assertEqual(self.cursor.execute.call_args.args[1], (OWNER, "youtube:new"))
        self.assertEqual(self.cursor.execute.call_count, 3)

    def test_payload_cannot_select_owner_or_supply_invalid_keys(self):
        for payload in ({"keys": ["youtube:x"], "accountId": OWNER},
                        {"keys": ["youtube:"]}, {"keys": ["no_separator"]},
                        {"keys": ["youtube:bad\nname"]}, {"keys": []},
                        {"keys": ["youtube:x"] * 101}):
            with self.assertRaises(ValueError):
                suppression.add_suppressions(self.connection, OWNER, payload)
        self.connection.cursor.assert_not_called()

    def test_limit_rejects_new_keys_without_writing(self):
        self.cursor.fetchone.return_value = (OWNER,)
        self.cursor.fetchall.return_value = [(f"youtube:creator{i}",) for i in range(1000)]
        with self.assertRaises(ValueError):
            suppression.add_suppressions(self.connection, OWNER, {"keys": ["youtube:new"]})
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_missing_owner_is_rejected(self):
        self.cursor.fetchone.return_value = None
        with self.assertRaises(PermissionError):
            suppression.add_suppressions(self.connection, OWNER, {"keys": ["youtube:new"]})
        self.assertEqual(self.cursor.execute.call_count, 1)

    def test_restore_removes_only_requested_keys_from_authenticated_owner(self):
        self.cursor.fetchone.return_value = (OWNER,)
        self.cursor.fetchall.return_value = [("youtube:other",)]
        result = suppression.change_suppressions(self.connection, OWNER,
            {"action": "remove", "keys": [" YouTube: CREATOR ", "youtube:creator"]})
        self.assertEqual(result, {"keys": ["youtube:other"]})
        calls = self.cursor.execute.call_args_list
        self.assertEqual(len(calls), 3)
        self.assertIn("DELETE", calls[1].args[0])
        self.assertEqual(calls[1].args[1], (OWNER, "youtube:creator"))

    def test_restore_rejects_owner_override(self):
        with self.assertRaises(ValueError):
            suppression.change_suppressions(self.connection, OWNER,
                {"action": "remove", "keys": ["youtube:creator"], "accountId": OWNER})
        self.connection.cursor.assert_not_called()
