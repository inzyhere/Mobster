"""Isolated receipt projection tests, independent of object-storage SDKs."""
import os
import unittest
import uuid
from unittest.mock import MagicMock, patch
from backend.mobster.social_mutation_receipts import change_once


class FollowReceiptReplay(unittest.TestCase):
    def setUp(self):
        self.owner, self.target = str(uuid.uuid4()), str(uuid.uuid4())
        self.connection = MagicMock()
        self.cur = self.connection.cursor.return_value.__enter__.return_value
        self.payload = {"targetId": self.target, "following": True}
        self.enterContext(patch.dict(os.environ, {"MOBSTER_ACCOUNT_PRIVACY_ENABLED": "true"}))

    def test_replay_projects_current_approved_pending_or_absent_pair(self):
        stored = {"targetId": self.target, "following": False, "relationshipState": "requested"}
        for current, expected in (
            ((True, False), {"targetId": self.target, "following": True, "receiptReplayed": True}),
            ((False, True), {"targetId": self.target, "following": False,
                             "receiptReplayed": True, "relationshipState": "requested"}),
            ((False, False), {"targetId": self.target, "following": False, "receiptReplayed": True}),
        ):
            self.cur.fetchone.return_value = current
            with patch("backend.mobster.social_mutation_receipts.mutation_receipt_once", return_value=(stored, True)):
                handler = MagicMock()
                value, replay = change_once(self.connection, self.owner, "/me/follow", self.payload,
                                            str(uuid.uuid4()), handler)
                self.assertEqual(value, expected)
                self.assertTrue(replay)
                handler.assert_not_called()
        self.assertEqual(stored["relationshipState"], "requested")

    def test_replay_strips_historical_count_without_changing_stored_receipt(self):
        stored = {"targetId": self.target, "following": True, "followerCount": 9}
        self.cur.fetchone.return_value = (False, False)
        with patch("backend.mobster.social_mutation_receipts.mutation_receipt_once", return_value=(stored, True)):
            value, replay = change_once(self.connection, self.owner, "/me/follow", self.payload,
                                        str(uuid.uuid4()), MagicMock())
        self.assertTrue(replay)
        self.assertEqual(value, {"targetId": self.target, "following": False, "receiptReplayed": True})
        self.assertEqual(stored["followerCount"], 9)

    def test_privacy_disabled_preserves_existing_receipt_contract(self):
        stored = {"targetId": self.target, "following": True, "followerCount": 9}
        with patch.dict(os.environ, {"MOBSTER_ACCOUNT_PRIVACY_ENABLED": "false"}), patch(
                "backend.mobster.social_mutation_receipts.mutation_receipt_once", return_value=(stored, True)):
            value, replay = change_once(self.connection, self.owner, "/me/follow", self.payload,
                                        str(uuid.uuid4()), MagicMock())
        self.assertTrue(replay)
        self.assertEqual(value, stored)
        self.cur.execute.assert_not_called()
