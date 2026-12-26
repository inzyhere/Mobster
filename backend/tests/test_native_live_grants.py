import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone
from unittest.mock import patch
from backend.mobster.native_live_grants import LiveGrantService, digest, authorized_edge
from backend.mobster.native_live_control import LiveNotFound

ROOM = "11111111-1111-4111-8111-111111111111"
OWNER = "22222222-2222-4222-8222-222222222222"
NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
TOKEN = "a"*43

class Connection:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.calls = []
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql, params): self.calls.append((sql, params))
    def fetchone(self): return next(self.rows)

@isolated_live_environment
class LiveGrantTests(unittest.TestCase):
    def setUp(self):
        flags=patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_CONTROL_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED":"true","MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_HLS_ROOM_ID":ROOM})
        flags.start()
        self.addCleanup(flags.stop)

    def test_disabled_playback_denies_issue_and_existing_grant(self):
        with patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"false"}):
            conn=Connection([])
            with self.assertRaises(LiveNotFound):
                LiveGrantService(conn).issue(OWNER,ROOM,"view")
            with self.assertRaises(PermissionError):
                LiveGrantService(conn).check(ROOM,"view",TOKEN)
            self.assertFalse(conn.calls)

    def test_issue_rotates_and_stores_only_digest(self):
        conn = Connection([(ROOM,), (NOW,)])
        with patch("backend.mobster.native_live_grants.secrets.token_urlsafe", return_value=TOKEN):
            result = LiveGrantService(conn).issue(OWNER, ROOM, "publish")
        self.assertEqual(result["grant"], TOKEN)
        query, params = conn.calls[-1]
        self.assertIn("ON CONFLICT", query)
        self.assertIn("LEAST(scheduled_end", query)
        self.assertIn(digest(TOKEN), params)
        self.assertNotIn(TOKEN, params)
        self.assertEqual(params[3],600)
        for sql, args in conn.calls:
            self.assertEqual(sql.count("%s"),len(args))

    def test_wss_policy_requires_explicit_camera_and_transport_opt_in(self):
        with patch.dict("os.environ", {
            "MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED": "true",
            "MOBSTER_NATIVE_CAMERA_ROOM_ID": ROOM,
            "MOBSTER_NATIVE_CAMERA_WSS_ENABLED": "false",
        }):
            self.assertEqual(LiveGrantService(Connection([(ROOM,), (NOW,)])).issue(
                OWNER, ROOM, "publish", native_camera=True)["publisherPolicy"], "native_rtmps_pilot")
            with patch.dict("os.environ", {"MOBSTER_NATIVE_CAMERA_WSS_ENABLED": "true"}):
                self.assertEqual(LiveGrantService(Connection([(ROOM,), (NOW,)])).issue(
                    OWNER, ROOM, "publish", native_camera=True)["publisherPolicy"], "native_wss_pilot")
                self.assertEqual(LiveGrantService(Connection([(ROOM,), (NOW,)])).issue(
                    OWNER, ROOM, "publish")["publisherPolicy"], "unavailable")
                with self.assertRaises(LiveNotFound):
                    LiveGrantService(Connection([])).issue(OWNER, ROOM, "view", native_camera=True)
            with patch.dict("os.environ", {"MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED": "false",
                                          "MOBSTER_NATIVE_CAMERA_WSS_ENABLED": "true"}):
                with self.assertRaises(LiveNotFound):
                    LiveGrantService(Connection([])).issue(OWNER, ROOM, "publish", native_camera=True)

    def test_noneligible_room_never_issues(self):
        conn = Connection([None])
        with self.assertRaises(LiveNotFound):
            LiveGrantService(conn).issue(OWNER, ROOM, "view")
        self.assertEqual(len(conn.calls),1)

    def test_edge_rechecks_all_eligibility(self):
        conn = Connection([(OWNER,NOW)])
        self.assertTrue(LiveGrantService(conn).check(ROOM,"view",TOKEN)["allowed"])
        query,params = conn.calls[-1]
        for condition in ("g.revoked_at IS NULL","g.expires_at>now()","account_block",
                          "interval '90 seconds'","rights_state = 'cleared'","viewer.account_status='active'"):
            self.assertIn(condition,query)
        self.assertEqual(params,(ROOM,"view",digest(TOKEN)))
        with self.assertRaises(PermissionError):
            LiveGrantService(Connection([None])).check(ROOM,"publish",TOKEN)

    def test_revoke_scoped_to_account_and_role(self):
        conn = Connection([])
        self.assertTrue(LiveGrantService(conn).revoke(OWNER,ROOM,"view")["revoked"])
        self.assertEqual(conn.calls[0][1],(ROOM,OWNER,"view"))

    def test_edge_credential_separate_from_ingest(self):
        with patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_EDGE_TOKEN":"a"*43,"MOBSTER_NATIVE_LIVE_INGEST_TOKEN":"b"*43}):
            self.assertTrue(authorized_edge("a"*43))
            self.assertFalse(authorized_edge("b"*43))
        with patch.dict("os.environ",{"MOBSTER_NATIVE_LIVE_EDGE_TOKEN":"a"*43,"MOBSTER_NATIVE_LIVE_INGEST_TOKEN":"a"*43}):
            self.assertFalse(authorized_edge("a"*43))
        with self.assertRaises(ValueError): digest("a"*43+"\n")
