import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from backend.mobster.account_privacy import handle
from backend.mobster.ephemeral_api import Problem, Request
from backend.mobster.follow_inbox_cursor import _decode, _encode, use_seek


class FollowInboxCursorTest(unittest.TestCase):
    owner = "11111111-1111-4111-8111-111111111111"
    other = "22222222-2222-4222-8222-222222222222"
    first = "33333333-3333-4333-8333-333333333333"
    second = "44444444-4444-4444-8444-444444444444"
    cutoff = datetime(2026, 1, 2, tzinfo=timezone.utc)
    last = cutoff - timedelta(seconds=1)

    def request(self, owner=None, **params):
        req = Request.__new__(Request)
        req.owner = owner or self.owner
        req.path = "me/follow-requests"
        req.route = req.path.split("/")
        req.method = "GET"
        req.params = {k: [v] for k, v in params.items()}
        req.api = SimpleNamespace(cursor_secret=b"synthetic-follow-page-secret")
        return req

    def test_initial_opt_in_and_continuation_are_bounded(self):
        req = self.request(cursorVersion="2", limit="1")
        c = MagicMock()
        c.fetchone.return_value = (self.cutoff,)
        c.fetchall.return_value = [
            (self.first, "one", "", None, self.last),
            (self.second, "two", "", None, self.last),
        ]
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED": "true"}):
            page = handle(c, req)
        self.assertEqual(len(page["items"]), 1)
        self.assertEqual(page["items"][0]["accountId"], self.first)
        token = page["nextCursor"]
        self.assertTrue(token.startswith("fi2."))
        self.assertEqual(c.execute.call_count, 2)
        self.assertEqual(c.execute.call_args.args[1], (self.owner, self.cutoff, 2))
        self.assertIn("r.created_at <= %s", c.execute.call_args.args[0])
        self.assertNotIn("OFFSET", c.execute.call_args.args[0])
        req.params["cursor"] = [token]
        c.reset_mock()
        c.fetchall.return_value = [(self.second,"two","",None,self.last)]
        # Roll back new issuance, but keep accepting already issued tokens.
        with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED": "false"}):
            tail = handle(c, req)
        self.assertEqual(tail["items"][0]["accountId"], self.second)
        self.assertIsNone(tail["nextCursor"])
        self.assertEqual(c.execute.call_count, 1)
        sql, args = c.execute.call_args.args
        self.assertIn("r.requester_id > %s", sql)
        self.assertIn("account_block", sql)
        self.assertEqual(args, (self.owner, self.cutoff, self.last, self.last, self.first, 2))

    def test_reject_tampered_cross_account_expired_and_oversized_before_query(self):
        req = self.request(cursorVersion="2", limit="1")
        token = _encode(req, self.cutoff, self.last, self.first, int(time.time()) + 600)
        self.assertEqual(_decode(req, token)[:3], (self.cutoff, self.last, self.first))
        for owner, invalid in (
            (self.owner, token[:20]+("A" if token[20]!="A" else "B")+token[21:]),
            (self.other, token),
            (self.owner, _encode(req, self.cutoff, self.last, self.first, int(time.time())-1)),
            (self.owner, "fi2."+"A"*1025),
            (self.owner, "fi2.invalid!"),
        ):
            c = MagicMock()
            with self.assertRaises(Problem):
                handle(c, self.request(owner=owner, cursor=invalid, limit="1"))
            c.execute.assert_not_called()

    def test_invalid_limits_and_duplicate_params_rejected_before_query(self):
        for limit in ("0","51","-2","abc","00001"):
            c = MagicMock()
            with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED": "true"}), self.assertRaises(Problem):
                handle(c, self.request(cursorVersion="2", limit=limit))
            c.execute.assert_not_called()
        c = MagicMock()
        req = self.request(cursorVersion="2")
        req.params["cursor"] = ["fi2.a","fi2.b"]
        with self.assertRaises(Problem):
            handle(c, req)
        c.execute.assert_not_called()

    def test_old_client_and_existing_old_cursor_never_silently_change_format(self):
        for flag in ("false", "true"):
            with patch.dict(os.environ, {"MOBSTER_FOLLOW_INBOX_SEEK_ENABLED": flag}):
                self.assertFalse(use_seek(self.request()))
                self.assertFalse(use_seek(self.request(cursorVersion="2",cursor="legacy")))
                self.assertEqual(use_seek(self.request(cursorVersion="2")), flag=="true")

if __name__ == "__main__":
    unittest.main()
