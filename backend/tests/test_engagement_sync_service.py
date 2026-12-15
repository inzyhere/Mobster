import json
import unittest
from unittest.mock import MagicMock

from backend.mobster import engagement_sync_service as sync

OWNER = "11111111-1111-4111-8111-111111111111"
EVENT = {"type": "like", "url": "https://example.com/video", "at": 1, "title": "Video"}


class EngagementSyncTests(unittest.TestCase):
    def setUp(self):
        self.connection = MagicMock()
        self.cursor = self.connection.cursor.return_value.__enter__.return_value

    def test_default_disabled(self):
        self.cursor.fetchone.return_value = None
        self.assertEqual(sync.get_state(self.connection, OWNER),
                         {"enabled": False, "revision": 0, "events": []})
        self.assertEqual(self.cursor.execute.call_args.args[1], (OWNER,))

    def test_upload_without_consent_rejected(self):
        self.cursor.fetchone.return_value = (False, 0, [])
        with self.assertRaises(sync.SyncDisabled):
            sync.change_state(self.connection, OWNER,
                {"action": "replace", "expectedRevision": 0, "events": [EVENT]})
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_stale_upload_after_revocation_and_reenable_rejected(self):
        self.cursor.fetchone.return_value = (True, 3, [])
        with self.assertRaises(sync.SyncConflict):
            sync.change_state(self.connection, OWNER,
                {"action": "replace", "expectedRevision": 1, "events": [EVENT]})
        self.assertEqual(self.cursor.execute.call_count, 2)

    def test_enable_is_explicit_and_empty(self):
        self.cursor.fetchone.side_effect = [(False, 0, []), (True, 1, [])]
        self.assertEqual(sync.change_state(self.connection, OWNER,
                        {"action": "enable", "expectedRevision": 0})["revision"], 1)
        self.assertEqual(self.cursor.execute.call_args.args[1], (True, "[]", OWNER))

    def test_revoke_clears_and_increments_revision(self):
        self.cursor.fetchone.side_effect = [(True, 4, [EVENT]), (False, 5, [])]
        result = sync.change_state(self.connection, OWNER, {"action": "disable"})
        self.assertEqual(result, {"enabled": False, "revision": 5, "events": []})
        sql, params = self.cursor.execute.call_args.args
        self.assertIn("revision = revision + 1", sql)
        self.assertEqual(params, (False, "[]", OWNER))

    def test_clear_preserves_consent(self):
        self.cursor.fetchone.side_effect = [(True, 4, [EVENT]), (True, 5, [])]
        self.assertTrue(sync.change_state(self.connection, OWNER, {"action": "clear"})["enabled"])
        self.assertEqual(self.cursor.execute.call_args.args[1], (True, "[]", OWNER))

    def test_replace_uses_owner_and_validated_payload(self):
        self.cursor.fetchone.side_effect = [(True, 1, []), (True, 2, [EVENT])]
        result = sync.change_state(self.connection, OWNER,
                                  {"action": "replace", "expectedRevision": 1, "events": [EVENT]})
        self.assertEqual(result["events"], [EVENT])
        enabled, payload, owner = self.cursor.execute.call_args.args[1]
        self.assertTrue(enabled)
        self.assertEqual(json.loads(payload), [EVENT])
        self.assertEqual(owner, OWNER)

    def test_invalid_event_fields_and_size(self):
        for events in [[dict(EVENT, accountId=OWNER)], [dict(EVENT, at=True)],
                       [dict(EVENT, url="https://u:p@example.com")],
                       [dict(EVENT, thumbnail="https://example.com/image")],
                       [EVENT] * 201, [dict(EVENT, title="x"*300)] * 200]:
            with self.assertRaises(ValueError):
                sync.encode_snapshot(events)

    def test_static_evidence_round_trips(self):
        for media in ("image", "text"):
            event = dict(EVENT, type=media+"_view_duration", media_type=media, value=20)
            self.assertEqual(json.loads(sync.encode_snapshot([event])), [event])

    def test_static_evidence_rejects_wrong_format_or_unbounded_duration(self):
        event = dict(EVENT, type="image_view_duration", media_type="image", value=10)
        for invalid in (dict(event, media_type="video"), dict(event, value=21),
                        dict(event, value=True), dict(event, media_type=[]),
                        dict(event, url="mobster-audio:"+OWNER)):
            with self.assertRaises(ValueError):
                sync.encode_snapshot([invalid])

    def test_stable_audio_identity_only(self):
        event = dict(EVENT, url="mobster-audio:"+OWNER, media_type="audio")
        self.assertEqual(json.loads(sync.encode_snapshot([event])), [event])
        for invalid in (dict(event, url="mobster-audio:"+OWNER+"?grant=secret"),
                        dict(event, url="file:///private/audio"), dict(event, media_type="image")):
            with self.assertRaises(ValueError):
                sync.encode_snapshot([invalid])

    def test_payload_cannot_select_another_owner(self):
        with self.assertRaises(ValueError):
            sync.change_state(self.connection, OWNER,
                              {"action": "disable", "accountId": OWNER})
        self.connection.cursor.assert_not_called()
