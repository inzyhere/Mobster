"""Opt-in private recommendation sync with bounded snapshots.

No upload is accepted until the owner explicitly enables sync. A revision
precondition prevents stale devices from silently overwriting a snapshot or
resurrecting data after consent is withdrawn or history is cleared.
"""
from __future__ import annotations

import json
import uuid
from urllib.parse import urlsplit

MAX_EVENTS = 200
MAX_BYTES = 32768
MAX_REVISION = 2**63 - 2
TYPES = frozenset({
    "impression", "watch_start", "watch_duration", "watch_complete", "replay",
    "search", "like", "unlike", "dislike", "undislike", "save", "unsave",
    "not_interested", "undo_not_interested", "swipe_away", "satisfied",
    "not_satisfied", "undo_satisfaction", "share_intent",
    "image_view_duration", "text_view_duration",
})
FIELDS = {"type", "url", "title", "creator", "platform", "topic", "query",
          "value", "duration", "surface", "position", "at", "media_type"}
MEDIA_TYPES = frozenset({"image", "text", "audio", "video", "live"})
STATIC_TYPES = {"image_view_duration": "image", "text_view_duration": "text"}


class SyncConflict(ValueError):
    pass


class SyncDisabled(ValueError):
    pass


def _account(account_id):
    return str(uuid.UUID(str(account_id)))


def _revision(value):
    if type(value) is not int or not 0 <= value <= MAX_REVISION:
        raise ValueError("invalid sync revision")
    return value


def _string(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError("invalid recommendation text")
    # Reject invalid Unicode before sending it to PostgreSQL.
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("invalid recommendation text") from exc
    return value


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid recommendation number")
    return value


def _url(value):
    value = _string(value, 2048)
    if not value:
        return value
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("invalid recommendation URL")
    if value.startswith("mobster-audio:"):
        # Stable catalogue identity, never a signed playback grant or arbitrary scheme.
        identifier = value.removeprefix("mobster-audio:")
        try:
            if str(uuid.UUID(identifier)) == identifier:
                return value
        except ValueError:
            pass
        raise ValueError("invalid native audio identity")
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            raise ValueError("invalid recommendation URL")
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("invalid recommendation URL") from exc
    return value


def encode_snapshot(events):
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise ValueError("at most 200 recommendation events are supported")
    clean = []
    for event in events:
        if not isinstance(event, dict) or set(event) - FIELDS:
            raise ValueError("invalid recommendation event fields")
        kind = event.get("type")
        if not isinstance(kind, str) or kind not in TYPES:
            raise ValueError("invalid recommendation event type")
        row = {"type": kind, "url": _url(event.get("url", "")),
               "at": _integer(event.get("at"), 0, 253402300799999)}
        if kind != "search" and not row["url"]:
            raise ValueError("media identity is required")
        if "media_type" in event:
            media = event["media_type"]
            if not isinstance(media, str) or media not in MEDIA_TYPES:
                raise ValueError("invalid recommendation media type")
            row["media_type"] = media
        if kind in STATIC_TYPES:
            if row.get("media_type") != STATIC_TYPES[kind] or row["url"].startswith("mobster-audio:"):
                raise ValueError("invalid static media evidence")
            _integer(event.get("value"), 1, 20)
        if row["url"].startswith("mobster-audio:") and row.get("media_type", "audio") != "audio":
            raise ValueError("invalid audio media type")
        for field, limit in (("title", 300), ("creator", 200), ("platform", 80),
                             ("topic", 300), ("query", 300), ("surface", 32)):
            if field in event:
                row[field] = _string(event[field], limit)
        for field, low, high in (("value", 0, 2**53 - 1),
                                 ("duration", 0, 2**53 - 1), ("position", -1, 1000000)):
            if field in event:
                row[field] = _integer(event[field], low, high)
        clean.append(row)
    # PostgreSQL JSONB text has extra separator spaces; the DB constraint
    # deliberately leaves headroom above the compact transport budget.
    encoded = json.dumps(clean, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_BYTES:
        raise ValueError("recommendation snapshot exceeds 32 KiB")
    return encoded


def _state(row):
    if not row:
        return {"enabled": False, "revision": 0, "events": []}
    enabled, revision, events = row
    return {"enabled": bool(enabled), "revision": int(revision),
            "events": events if enabled else []}


def get_state(connection, account_id):
    account_id = _account(account_id)
    with connection.cursor() as cur:
        cur.execute("""SELECT enabled, revision, events FROM mobster_engagement_sync
                       WHERE account_id = %s""", (account_id,))
        return _state(cur.fetchone())


def change_state(connection, account_id, payload):
    account_id = _account(account_id)
    if not isinstance(payload, dict):
        raise ValueError("sync action is required")
    action = payload.get("action")
    if action == "replace":
        if set(payload) != {"action", "expectedRevision", "events"}:
            raise ValueError("snapshot and revision are required")
        expected = _revision(payload["expectedRevision"])
        encoded = encode_snapshot(payload["events"])
    elif action == "enable":
        if set(payload) != {"action", "expectedRevision"}:
            raise ValueError("sync revision is required")
        expected = _revision(payload["expectedRevision"])
    elif action == "clear_search":
        if set(payload) - {"action", "term"}:
            raise ValueError("unexpected search cleanup fields")
        term = _string(payload["term"], 300) if "term" in payload else None
    elif action in ("disable", "clear"):
        if set(payload) != {"action"}:
            raise ValueError("unexpected sync fields")
    else:
        raise ValueError("invalid sync action")

    with connection.cursor() as cur:
        # All writers, including privacy actions, lock the same owner row.
        cur.execute("""INSERT INTO mobster_engagement_sync (account_id)
                       VALUES (%s) ON CONFLICT (account_id) DO NOTHING""", (account_id,))
        cur.execute("""SELECT enabled, revision, events FROM mobster_engagement_sync
                       WHERE account_id = %s FOR UPDATE""", (account_id,))
        current = _state(cur.fetchone())
        if action in ("enable", "replace") and current["revision"] != expected:
            raise SyncConflict("sync state changed; reload before updating")
        if action == "replace" and not current["enabled"]:
            raise SyncDisabled("recommendation sync is disabled")
        if action == "enable" and current["enabled"]:
            return current
        if action == "enable":
            enabled, snapshot = True, "[]"
        elif action == "disable":
            enabled, snapshot = False, "[]"
        elif action == "clear":
            enabled, snapshot = current["enabled"], "[]"
        elif action == "clear_search":
            enabled = current["enabled"]
            snapshot = encode_snapshot([event for event in current["events"]
                if not (event.get("type") == "search" and
                        (term is None or event.get("title") == term))])
        else:
            enabled, snapshot = True, encoded
        # A clear/disable increments the revision even when already empty.
        # Devices holding an earlier revision must not restore that snapshot.
        cur.execute("""UPDATE mobster_engagement_sync
                       SET enabled = %s, events = %s::jsonb,
                           revision = revision + 1, updated_at = now()
                       WHERE account_id = %s
                       RETURNING enabled, revision, events""",
                    (enabled, snapshot, account_id))
        return _state(cur.fetchone())


def prune_watch_history(connection, account_id, url=None):
    """Called in the same transaction as a confirmed library history deletion."""
    account_id = _account(account_id)
    if url is not None:
        url = _url(url)
    with connection.cursor() as cur:
        # 022 can be deployed independently while 023 awaits administration.
        cur.execute("SELECT to_regclass('mobster_engagement_sync')")
        if cur.fetchone()[0] is None:
            return
        cur.execute("""SELECT enabled, revision, events FROM mobster_engagement_sync
                       WHERE account_id = %s FOR UPDATE""", (account_id,))
        row = cur.fetchone()
        if not row:
            return
        current = _state(row)
        events = [event for event in current["events"]
                  if not (event.get("type") in {"watch_start", "watch_duration", "watch_complete", "replay"}
                          and (url is None or event.get("url") == url))]
        cur.execute("""UPDATE mobster_engagement_sync
                       SET events = %s::jsonb, revision = revision + 1, updated_at = now()
                       WHERE account_id = %s""", (encode_snapshot(events), account_id))
