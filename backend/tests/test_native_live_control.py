import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from backend.mobster.native_live_control import (
    LiveRoomControl, LiveConflict, LiveNotFound, transition, authorized_ingest, instant,
)

ROOM = "11111111-1111-4111-8111-111111111111"
CONTENT = "22222222-2222-4222-8222-222222222222"
NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


class Connection:
    def __init__(self, state="scheduled", sequence=0, action=None, observed=None, eligible=True):
        self.row = (ROOM, CONTENT, NOW-timedelta(minutes=10), NOW+timedelta(hours=1),
                    state, observed if state=="broadcasting" else None, observed, sequence,
                    action, observed, eligible, NOW, None, "catalogue_asset")
        self.calls = []
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, query, params): self.calls.append((query, params))
    def fetchone(self): return self.row


@isolated_live_environment
class LiveControlTests(unittest.TestCase):
    def test_terminal_states_never_restart(self):
        self.assertEqual(transition("scheduled", "start"), "broadcasting")
        self.assertEqual(transition("broadcasting", "end"), "ended")
        for state in ("ended", "cancelled"):
            for action in ("start", "heartbeat", "end", "cancel"):
                with self.assertRaises(LiveConflict): transition(state, action)

    def test_fresh_ingest_start_and_exact_retry(self):
        observed = NOW-timedelta(seconds=5)
        payload = {"action":"start", "sequence":1, "observedAt":observed.isoformat()}
        connection = Connection()
        self.assertEqual(LiveRoomControl(connection).ingest(ROOM, payload)["roomState"], "broadcasting")
        self.assertEqual(connection.calls[-1][1][2], observed)
        retry = Connection("broadcasting", 1, "start", observed)
        self.assertEqual(LiveRoomControl(retry).ingest(ROOM, payload)["heartbeatAt"], observed.isoformat())
        self.assertEqual(len(retry.calls), 1)

    def test_stale_and_ineligible_heartbeat_rejected(self):
        for seconds, eligible, error in ((31, True, ValueError), (5, False, LiveConflict)):
            connection = Connection("broadcasting", 1, "start", NOW-timedelta(minutes=1), eligible)
            with self.assertRaises(error):
                LiveRoomControl(connection).ingest(ROOM, {"action":"heartbeat", "sequence":2,
                    "observedAt":(NOW-timedelta(seconds=seconds)).isoformat()})
            self.assertEqual(len(connection.calls), 1)

    def test_owner_cannot_start(self):
        with self.assertRaises(ValueError):
            LiveRoomControl(Connection()).owner_action("owner", ROOM, "start")

    def test_edge_cleanup_terminal_and_idempotent(self):
        connection = Connection()
        connection.row = ("broadcasting", None, None)
        with patch.dict("os.environ", {"MOBSTER_LIVE_ROOM_ID":ROOM}):
            service=LiveRoomControl(connection)
            self.assertFalse(service.edge_cleanup(ROOM,{})["cleanupRequired"])
            with self.assertRaises(LiveConflict):
                service.edge_cleanup(ROOM,{"acknowledge":True})
            with self.assertRaises(ValueError):
                service.edge_cleanup(ROOM,{"acknowledge":1})
            with self.assertRaises(LiveNotFound):
                service.edge_cleanup(CONTENT,{})
            connection.row = ("ended",NOW,None)
            self.assertTrue(service.edge_cleanup(ROOM,{})["cleanupRequired"])
            self.assertTrue(service.edge_cleanup(ROOM,{"acknowledge":True})["acknowledged"])
            connection.row = ("ended",NOW,NOW)
            self.assertTrue(service.edge_cleanup(ROOM,{"acknowledge":True})["acknowledged"])
            self.assertIn("COALESCE(acknowledged_at,now())",connection.calls[-1][0])

    def test_control_secret_required(self):
        with patch.dict("os.environ", {"MOBSTER_NATIVE_LIVE_INGEST_TOKEN":"x"*43}):
            self.assertTrue(authorized_ingest("x"*43))
            self.assertFalse(authorized_ingest("y"*43))
        with patch.dict("os.environ", {"MOBSTER_NATIVE_LIVE_INGEST_TOKEN":""}):
            self.assertFalse(authorized_ingest(""))
