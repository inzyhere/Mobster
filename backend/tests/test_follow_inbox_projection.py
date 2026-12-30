"""Bounded follow-request projection preserves legacy response and eligibility."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from backend.mobster.account_privacy import handle
from backend.mobster.creator_assets import AVATAR_GATE, AVATAR_LOOKUP
from backend.mobster.ephemeral_api import Request


class FollowInboxProjectionTest(unittest.TestCase):
    def request(self, limit=50):
        req = Request.__new__(Request)
        req.owner = "11111111-1111-4111-8111-111111111111"
        req.path = "me/follow-requests"
        req.route = req.path.split("/")
        req.method = "GET"
        req.params = {"limit": [str(limit)]}
        req.api = SimpleNamespace(cursor_secret=b"synthetic-follow-page-secret")
        return req

    def test_one_statement_preserves_response_shape_and_cursor(self):
        request = self.request()
        rows = [(f"member-{i}", "m_hidden" if i == 0 else "member", "", None if i%2 else f"asset-{i}") for i in range(51)]
        old = MagicMock()
        old.fetchall.return_value = [row[:3] for row in rows]
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED": "false"}), patch(
            "backend.mobster.creator_assets.avatar_id", side_effect=[r[3] for r in rows[:50]]
        ) as lookup:
            legacy = handle(old,request)
        self.assertEqual(lookup.call_count,50)
        new = MagicMock()
        new.fetchall.return_value = rows
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED": "true"}), patch(
            "backend.mobster.creator_assets.avatar_id", side_effect=AssertionError("unexpected nested query")
        ):
            projected = handle(new,request)
        self.assertEqual(projected,legacy)
        self.assertEqual(len(projected["items"]),50)
        self.assertEqual(projected["items"][0]["username"],"")
        self.assertEqual(projected["items"][0]["displayName"],"Mobster member")
        self.assertIsNotNone(projected["nextCursor"])
        self.assertEqual(old.execute.call_count,1)
        self.assertEqual(new.execute.call_count,1)
        sql,args = new.execute.call_args.args
        self.assertIn(AVATAR_LOOKUP,sql)
        self.assertIn(AVATAR_GATE,sql)
        self.assertIn("av.account_id = a.account_id",sql)
        self.assertIn("a.account_status='active'",sql)
        self.assertIn("account_block",sql)
        self.assertIn("ORDER BY r.created_at DESC,r.requester_id LIMIT %s OFFSET %s",sql)
        self.assertEqual(args,(request.owner,51,0))
        request.params["cursor"] = [projected["nextCursor"]]
        new.fetchall.return_value = rows[-1:]
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED":"true"}):
            next_page = handle(new,request)
        self.assertEqual(next_page["items"][0]["accountId"],"member-50")
        self.assertIsNone(next_page["nextCursor"])
        self.assertEqual(new.execute.call_args.args[1],(request.owner,51,50))

    def test_disabled_by_default_and_unknown_value(self):
        c = MagicMock()
        c.fetchall.return_value = []
        for v in ("","false","TRUE","1"):
            with patch.dict(os.environ,{"MOBSTER_FOLLOW_INBOX_BATCH_ENABLED":v}):
                self.assertEqual(handle(c,self.request()),{"items":[],"nextCursor":None})
                self.assertNotIn(AVATAR_LOOKUP,c.execute.call_args.args[0])

if __name__ == "__main__":
    unittest.main()
