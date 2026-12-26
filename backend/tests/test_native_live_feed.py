"""Native Live metadata contract; no real database or streaming service required."""
import io
import json
import os
import unittest
from backend.tests.live_env import isolated_live_environment
from datetime import datetime, timezone
from unittest.mock import patch

from backend.mobster.feed_repository import PostgresFeedRepository, InvalidFeedSession, InvalidFeedCursor
from backend.mobster.http_api import FeedHttpApi
from backend.mobster.rate_limit import DatabaseRateLimitMiddleware

ROOM = "11111111-1111-4111-8111-111111111111"
CONTENT = "22222222-2222-4222-8222-222222222222"
OWNER = "33333333-3333-4333-8333-333333333333"
TIME = datetime(2026, 12, 11, tzinfo=timezone.utc)
TOKEN = "x" * 43


class Connection:
    def __init__(self):
        self.calls = []
        self.rows = [(ROOM, CONTENT, OWNER, "creator", "Room", TIME, TIME, "live", TIME, "en", 0.0, ["music"]),
                     ("44444444-4444-4444-8444-444444444444", "55555555-5555-4555-8555-555555555555", OWNER, "creator", "Later", TIME, TIME, "upcoming", TIME, "en", 0.0, [])]
    def cursor(self):
        return self
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def execute(self, query, params):
        self.calls.append((query, params))
    def fetchall(self):
        return self.rows
    def commit(self):
        pass
    def rollback(self):
        pass
    def close(self):
        pass


@isolated_live_environment
class LiveFeedTests(unittest.TestCase):
    def setUp(self):
        self.connection = Connection()
        self.repo = PostgresFeedRepository(self.connection, b"s" * 32)
        self.repo._resolve_session = lambda token: ("session-one", OWNER)
        self.repo._ranking_profile = lambda candidates, owner, session, surface: ({}, {x["contentId"]:x for x in candidates})
        flags=patch.dict(os.environ, {"MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"false"})
        flags.start()
        self.addCleanup(flags.stop)

    def test_metadata_only_and_keyset(self):
        result = self.repo.get_live_feed(TOKEN, account_id=OWNER, limit=1)
        self.assertEqual(result["items"][0]["roomId"], ROOM)
        self.assertEqual(result["items"][0]["liveState"], "live")
        self.assertIsNone(result["items"][0]["mediaUrl"])
        self.assertEqual(result["items"][0]["playbackPolicy"], "unavailable")
        self.assertTrue(result["hasMore"])
        query, params = self.connection.calls[-1]
        self.assertEqual(query.count("%s"), len(params))
        for clause in ("rights_state = 'cleared'", "moderation_state = 'approved'", "safety_state = 'clean'",
                       "account_block", "feed_item_feedback", "interval '90 seconds'", "scheduled_end > now()"):
            self.assertIn(clause, query)
        self.assertNotIn("INSERT INTO feed_session_item", query)
        self.repo.get_live_feed(TOKEN, account_id=OWNER, cursor=result["nextCursor"], limit=1)
        self.assertEqual(self.connection.calls[-1][1][2], ROOM)

    def test_viewer_capability_only_for_configured_live_room(self):
        with patch.dict(os.environ, {"MOBSTER_NATIVE_LIVE_CONTROL_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED":"true","MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED":"true",
            "MOBSTER_NATIVE_LIVE_HLS_ROOM_ID":ROOM}):
            result=self.repo.get_live_feed(TOKEN,account_id=OWNER,limit=2)
            by_id={row["roomId"]:row for row in result["items"]}
            self.assertTrue(by_id[ROOM]["viewerAccess"])
            self.assertFalse(by_id["44444444-4444-4444-8444-444444444444"]["viewerAccess"])
            self.assertIsNone(by_id[ROOM]["mediaUrl"])
        self.assertFalse(self.repo.get_live_feed(TOKEN,account_id=OWNER,limit=1)["items"][0]["viewerAccess"])

    def test_cursor_requires_original_session_and_owner(self):
        result = self.repo.get_live_feed(TOKEN, account_id=OWNER, limit=1)
        cursor = result["nextCursor"]
        with self.assertRaises(InvalidFeedSession):
            self.repo.get_live_feed(account_id=OWNER, cursor=cursor)
        with self.assertRaises(InvalidFeedSession):
            self.repo.get_live_feed(TOKEN, account_id=None, cursor=cursor)
        self.repo._resolve_session = lambda token: ("different-session", OWNER)
        with self.assertRaises(InvalidFeedCursor):
            self.repo.get_live_feed(TOKEN, account_id=OWNER, cursor=cursor)

    def test_http_opt_in_and_no_vod_signer(self):
        connection = Connection()
        class Repo:
            def __init__(self, *args): pass
            def get_live_feed(self, **kwargs):
                return {"items": [{"roomId": ROOM, "contentId": CONTENT, "mediaType": "video",
                                    "mediaUrl": None}], "nextCursor": None, "hasMore": False}
        class Signer:
            def resolve_published_asset(self, *args, **kwargs):
                raise AssertionError("room metadata must not invoke VOD signing")
        api = FeedHttpApi(lambda: connection, b"s"*32, lambda token: OWNER,
                          repository_factory=Repo, media_delivery=Signer())
        def request():
            statuses = []
            payload = b"".join(api({"PATH_INFO": "/feed", "REQUEST_METHOD": "GET",
                "QUERY_STRING": "surface=live", "wsgi.input": io.BytesIO()},
                lambda status, headers: statuses.append(status)))
            return statuses[0], json.loads(payload)
        with patch.dict(os.environ, {"MOBSTER_NATIVE_LIVE_ENABLED": "false"}):
            self.assertEqual(request()[0], "503 Service Unavailable")
        with patch.dict(os.environ, {"MOBSTER_NATIVE_LIVE_ENABLED": "true"}):
            status, result = request()
            self.assertEqual(status, "200 OK")
            self.assertIsNone(result["items"][0]["mediaUrl"])

    def test_live_rate_limit_fails_closed(self):
        middleware = DatabaseRateLimitMiddleware(lambda *_: self.fail("must not pass"), lambda: None, b"s"*32)
        def unavailable(*args):
            raise RuntimeError("unavailable")
        middleware._consume = unavailable
        statuses = []
        middleware({"PATH_INFO": "/feed", "REQUEST_METHOD": "GET", "QUERY_STRING": "surface=live"},
                   lambda status, headers: statuses.append(status))
        self.assertEqual(statuses, ["503 Service Unavailable"])
