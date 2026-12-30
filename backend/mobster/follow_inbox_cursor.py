"""Versioned follow-inbox seek continuation. No generic cursor changes."""
from __future__ import annotations

import base64
import hmac
import json
import re
import time
import uuid
from datetime import datetime, timezone

from .ephemeral_api import check, enabled

_PREFIX = "fi2."
_PURPOSE = b"mobster/follow-inbox/v2|"
_ROUTE = "me/follow-requests"
_ORDER = "created_at:desc,requester_id:asc"
_TTL = 900
_MAX_TOKEN_LENGTH = 1024
_FIELDS = {"v", "kid", "route", "viewer", "order", "cutoff", "last", "id", "exp"}


def _signature(req, raw):
    return req.mac(_PURPOSE + raw)


def _viewer(req):
    return _signature(req, b"viewer").hex()


def _stamp(value):
    check(isinstance(value, str) and len(value) <= 40, 400, "invalid_cursor")
    try:
        parsed = datetime.fromisoformat(value)
        check(parsed.tzinfo is not None, 400, "invalid_cursor")
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        check(False, 400, "invalid_cursor")


def _encode(req, cutoff, last, requester, expires):
    body = dict(v=2, kid="1", route=_ROUTE, viewer=_viewer(req), order=_ORDER,
                cutoff=cutoff.astimezone(timezone.utc).isoformat(),
                last=last.astimezone(timezone.utc).isoformat(), id=str(requester), exp=expires)
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    token = base64.urlsafe_b64encode(raw + _signature(req, raw)).decode("ascii").rstrip("=")
    return _PREFIX + token


def _decode(req, token):
    check(isinstance(token, str) and len(token) <= _MAX_TOKEN_LENGTH and token.startswith(_PREFIX),
          400, "invalid_cursor")
    encoded = token[len(_PREFIX):]
    check(bool(re.fullmatch(r"[A-Za-z0-9_-]+", encoded)), 400, "invalid_cursor")
    try:
        data = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError):
        check(False, 400, "invalid_cursor")
    check(len(data) > 32 and base64.urlsafe_b64encode(data).decode("ascii").rstrip("=") == encoded,
          400, "invalid_cursor")
    raw, mac = data[:-32], data[-32:]
    check(hmac.compare_digest(mac, _signature(req, raw)), 400, "invalid_cursor")
    try:
        body = json.loads(raw)
        check(isinstance(body, dict) and set(body) == _FIELDS, 400, "invalid_cursor")
        check(type(body["v"]) is int and body["v"] == 2 and body["kid"] == "1"
              and body["route"] == _ROUTE and body["order"] == _ORDER
              and isinstance(body["viewer"], str) and hmac.compare_digest(body["viewer"], _viewer(req)),
              400, "invalid_cursor")
        now = int(time.time())
        check(type(body["exp"]) is int and now < body["exp"] <= now + _TTL, 400, "cursor_expired")
        cutoff, last = _stamp(body["cutoff"]), _stamp(body["last"])
        requester = str(uuid.UUID(body["id"]))
        check(requester == body["id"] and last <= cutoff, 400, "invalid_cursor")
        return cutoff, last, requester, body["exp"]
    except (ValueError, TypeError, AttributeError, UnicodeError):
        check(False, 400, "invalid_cursor")


def _single(req, name, default=None):
    values = req.params.get(name)
    if values is None:
        return default
    check(len(values) == 1, 400, "invalid_cursor")
    return values[0]


def use_seek(req):
    """Honor issued v2 cursors through flag rollback; old cursors stay old."""
    token = _single(req, "cursor")
    version = _single(req, "cursorVersion")
    check(version in (None, "2"), 400, "invalid_cursor")
    if token is not None:
        check(len(token) <= _MAX_TOKEN_LENGTH, 400, "invalid_cursor")
        return token.startswith(_PREFIX)
    return version == "2" and enabled("FOLLOW_INBOX_SEEK")


def seek_page(c, req, projection, inbox, mapper):
    """Queries supplied by the fixed follow-inbox handler, never user SQL."""
    check(req.path == _ROUTE and req.method == "GET", 400, "invalid_cursor")
    limit_text = _single(req, "limit", "20")
    check(isinstance(limit_text, str) and bool(re.fullmatch(r"[0-9]{1,2}", limit_text)),
          400, "invalid_cursor")
    limit = int(limit_text)
    check(1 <= limit <= 50, 400, "invalid_cursor")
    token = _single(req, "cursor")
    if token is None:
        # Use the database clock, not the application host clock, for the
        # publication boundary. The expiry bounds traversal lifetime.
        c.execute("SELECT statement_timestamp()")
        cutoff = c.fetchone()[0]
        expires = int(time.time()) + _TTL
        predicate = " AND r.created_at <= %s"
        params = (req.owner, cutoff)
    else:
        cutoff, last, requester, expires = _decode(req, token)
        predicate = """ AND r.created_at <= %s
            AND (r.created_at < %s OR (r.created_at = %s AND r.requester_id > %s))"""
        params = (req.owner, cutoff, last, last, requester)
    c.execute(projection + ", r.created_at" + inbox + predicate
              + " ORDER BY r.created_at DESC,r.requester_id LIMIT %s", (*params, limit + 1))
    rows = c.fetchall()
    displayed = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        boundary = displayed[-1]
        next_cursor = _encode(req, cutoff, boundary[-1], boundary[0], expires)
    return {"items": [mapper(*r[:-1]) for r in displayed], "nextCursor": next_cursor}
