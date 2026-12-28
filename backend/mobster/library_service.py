"""Private library state for external and catalogue video links.

All operations are scoped to the authenticated Mobster account. URLs are
stored as metadata, not fetched. Explicit state changes are safe to repeat.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from datetime import datetime
from urllib.parse import urlsplit

KINDS = {"saved", "liked", "disliked", "history"}
HISTORY_LIMIT = 500
COLLECTION_LIMIT = 5000
MAX_PAGE = 100
MUTATION_RECEIPT_LIMIT = 5000
MUTATION_RECEIPT_DAYS = 30


class LibraryLimitReached(ValueError):
    pass


class LibraryMutationConflict(ValueError):
    pass


class LibraryMutationReceiptLimit(ValueError):
    pass


def _scope(account_id, kind):
    if kind not in KINDS:
        raise ValueError("invalid library collection")
    return str(uuid.UUID(str(account_id)))


def _url(value, *, optional=False):
    if optional and value == "":
        return ""
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        raise ValueError("invalid video URL")
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in value):
        raise ValueError("invalid video URL")
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {"https", "http"} or not parts.hostname
                or parts.username is not None or parts.password is not None):
            raise ValueError("invalid video URL")
        _ = parts.port
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid video URL") from exc
    return value


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError("invalid video metadata")
    return value


def _hash(url):
    return hashlib.sha256(url.encode("utf-8")).digest()


def _cursor(row):
    raw = json.dumps([row[5].isoformat(), bytes(row[6]).hex()], separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _decode_cursor(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 256:
        raise ValueError("invalid library cursor")
    try:
        stamp, digest = json.loads(base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True))
        stamp = datetime.fromisoformat(stamp)
        digest = bytes.fromhex(digest)
        if stamp.tzinfo is None or len(digest) != 32:
            raise ValueError("invalid library cursor")
        return stamp, digest
    except (ValueError, TypeError, UnicodeError, OverflowError) as exc:
        raise ValueError("invalid library cursor") from exc


def list_entries(connection, account_id, kind, *, limit=50, cursor=None):
    account_id = _scope(account_id, kind)
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE:
        raise ValueError("limit must be between 1 and 100")
    params = [account_id, kind]
    where = ""
    if cursor is not None:
        stamp, digest = _decode_cursor(cursor)
        where = " AND (recorded_at, url_hash) < (%s, %s)"
        params.extend((stamp, digest))
    params.append(limit + 1)
    with connection.cursor() as cur:
        cur.execute(
            """SELECT url, title, thumbnail, uploader, platform, recorded_at, url_hash
               FROM mobster_library_entry WHERE account_id = %s AND kind = %s"""
            + where + " ORDER BY recorded_at DESC, url_hash DESC LIMIT %s", params,
        )
        rows = cur.fetchall()
    page = rows[:limit]
    return {
        "items": [{"url": r[0], "title": r[1], "thumbnail": r[2], "uploader": r[3],
                   "platform": r[4], "watchedAt": int(r[5].timestamp() * 1000)}
                  for r in page],
        "nextCursor": _cursor(page[-1]) if len(rows) > limit else None,
    }


def get_entry(connection, account_id, kind, entry_key):
    """Resolve a private library row by its stable opaque key, scoped to the viewer.

    This lets local presentation caches omit arbitrary/signed URLs. It never
    fetches a URL or issues a playback grant; the existing authorized player
    still resolves current media permissions as usual.
    """
    account_id = _scope(account_id, kind)
    if not isinstance(entry_key, str) or re.fullmatch(r"[0-9a-f]{64}", entry_key) is None:
        raise ValueError("invalid library entry key")
    with connection.cursor() as cur:
        cur.execute("""SELECT url, title, thumbnail, uploader, platform, recorded_at
                       FROM mobster_library_entry
                       WHERE account_id = %s AND kind = %s AND url_hash = %s""",
                    (account_id, kind, bytes.fromhex(entry_key)))
        row = cur.fetchone()
    if row is None:
        return {"item": None}
    return {"item": {"url": row[0], "title": row[1], "thumbnail": row[2],
                     "uploader": row[3], "platform": row[4],
                     "watchedAt": int(row[5].timestamp() * 1000)}}


def _public_reaction_key(cur, url):
    from .discussion_targets import external_discussion_key
    try:
        return external_discussion_key(cur, url)
    except ValueError:
        # Local files, private links and unsupported URLs remain private.
        return None


def public_video_like_count(cur, owner, key):
    cur.execute("""SELECT count(*) FROM mobster_library_entry l
        JOIN fluxhub_account a ON a.account_id=l.account_id AND a.account_status='active'
        WHERE l.public_reaction_key=%s AND l.kind='liked'
          AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
            (b.blocker_account_id=%s AND b.blocked_account_id=l.account_id)
            OR (b.blocked_account_id=%s AND b.blocker_account_id=l.account_id))""",
        (key, owner, owner))
    return int(cur.fetchone()[0])


def reaction_state(connection, account_id, url, *, public_reaction=False):
    account_id = _scope(account_id, "saved")
    url = _url(url)
    digest = _hash(url)
    with connection.cursor() as cur:
        key = _public_reaction_key(cur, url) if public_reaction else None
        if key is not None:
            # Historic private likes are not public. The new public control
            # reflects only explicitly published canonical reactions.
            cur.execute("""SELECT kind FROM mobster_library_entry
                WHERE account_id=%s AND ((kind='saved' AND url_hash=%s)
                    OR (kind IN ('liked','disliked') AND public_reaction_key=%s))""",
                (account_id, digest, key))
            selected = {row[0] for row in cur.fetchall()}
            return {kind: kind in selected for kind in ("saved", "liked", "disliked")}
        cur.execute("""SELECT kind FROM mobster_library_entry
                       WHERE account_id = %s AND url_hash = %s
                         AND kind IN ('saved', 'liked', 'disliked')""",
                    (account_id, digest))
        selected = {row[0] for row in cur.fetchall()}
    return {kind: kind in selected for kind in ("saved", "liked", "disliked")}


def change_entry_once(connection, account_id, kind, payload, mutation_id):
    """Serialize receipt check and mutation in the same database transaction.

    Explicit actions only: an ambiguous UI toggle never enters this protocol.
    Cross-account receipts cannot be read or replayed. The endpoint emits its
    realtime invalidation only on the original successful mutation.
    """
    account_id = _scope(account_id, kind)
    if not isinstance(payload, dict) or payload.get("action") not in {"put", "remove", "clear"}:
        raise ValueError("explicit library action is required")
    return mutation_receipt_once(connection, account_id, kind, payload, mutation_id,
                                 lambda: change_entry(connection, account_id, kind, payload))


def mutation_receipt_once(connection, account_id, namespace, payload, mutation_id, apply):
    """Shared account receipt transaction; namespaces prevent cross-route replay.
    Historical library fingerprint bytes remain unchanged."""
    account_id = str(uuid.UUID(str(account_id)))
    if not isinstance(mutation_id, str) or len(mutation_id) != 36:
        raise ValueError("invalid mutation ID")
    try:
        parsed = uuid.UUID(mutation_id)
    except (ValueError, AttributeError) as exc:
        raise ValueError("invalid mutation ID") from exc
    if str(parsed) != mutation_id or parsed.version != 4 or not isinstance(payload, dict):
        raise ValueError("invalid mutation ID or payload")
    canonical = json.dumps([namespace, payload], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    request_hash = hashlib.sha256(canonical.encode("utf-8")).digest()
    with connection.cursor() as cur:
        # Separate receipt lock acquired before existing library/post locks.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("mobster:library-receipt:" + account_id,))
        cur.execute("""SELECT request_sha256, result FROM mobster_library_mutation_receipt
                       WHERE account_id=%s AND mutation_id=%s""", (account_id, mutation_id))
        row = cur.fetchone()
        if row is not None:
            if bytes(row[0]) != request_hash:
                raise LibraryMutationConflict("mutation ID already used for a different action")
            result = row[1] if isinstance(row[1], dict) else json.loads(row[1])
            return result, True
        # Never discard young receipts. A bounded client retries for at most seven days.
        cur.execute("""DELETE FROM mobster_library_mutation_receipt WHERE account_id=%s
                       AND created_at < now() - (%s * interval '1 day')""", (account_id, MUTATION_RECEIPT_DAYS))
        # Opportunistic bounded expiry also removes receipts from inactive users.
        # The expiry index avoids scanning live rows; skip locked rows so accounts
        # never block one another during this maintenance.
        cur.execute("""DELETE FROM mobster_library_mutation_receipt r USING (
                       SELECT account_id, mutation_id FROM mobster_library_mutation_receipt
                       WHERE created_at < now() - (%s * interval '1 day')
                       ORDER BY created_at LIMIT 64 FOR UPDATE SKIP LOCKED) expired
                       WHERE r.account_id=expired.account_id AND r.mutation_id=expired.mutation_id""",
                    (MUTATION_RECEIPT_DAYS,))
        cur.execute("SELECT count(*) FROM mobster_library_mutation_receipt WHERE account_id=%s", (account_id,))
        if cur.fetchone()[0] >= MUTATION_RECEIPT_LIMIT:
            raise LibraryMutationReceiptLimit("library mutation receipt capacity reached")
    result = apply()
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_library_mutation_receipt(account_id,mutation_id,request_sha256,result)
                       VALUES (%s,%s,%s,%s::jsonb)""",
                    (account_id, mutation_id, request_hash, json.dumps(result, separators=(",", ":"))))
    return result, False


def change_entry(connection, account_id, kind, payload):
    account_id = _scope(account_id, kind)
    if not isinstance(payload, dict):
        raise ValueError("library action is required")
    public_reaction = "publicReaction" in payload
    if public_reaction:
        if payload["publicReaction"] is not True or kind not in {"liked", "disliked"} or "postId" in payload:
            raise ValueError("invalid public video reaction")
        payload = dict(payload)
        payload.pop("publicReaction")
    if "postId" in payload and kind in {"liked", "disliked"}:
        # Player reactions and public counts commit together. Never store a signed
        # playback URL or use a caller's metadata as evidence of eligibility.
        from .community_reactions import set_post_like
        entry = dict(payload)
        post = str(uuid.UUID(str(entry.pop("postId"))))
        url = urlsplit(_url(entry.get("url")))
        if (url.scheme != "https" or url.query or url.fragment or
                url.path not in ("/v1/community/media/" + post, "/v1/community/assets/" + post)):
            raise ValueError("invalid post reference")
        remove = entry.get("action") == "remove"
        action = "none" if remove else ("like" if kind == "liked" else "dislike")
        try:
            vote = set_post_like(connection, account_id, {"postId": post, "reaction": action})
        except ValueError as exc:
            if not remove or str(exc) != "post unavailable":
                raise
            # A viewer can still remove a withdrawn video from their own library.
            return change_entry(connection, account_id, kind, entry)
        result = change_entry(connection, account_id, kind, entry)
        result.update(vote)
        return result
    action = payload.get("action")
    if action == "clear":
        if kind != "history" or set(payload) != {"action"}:
            raise ValueError("only watch history can be cleared")
    elif action == "remove":
        if set(payload) != {"action", "url"}:
            raise ValueError("a video URL is required")
        url = _url(payload["url"])
    elif action == "put":
        if set(payload) - {"action", "url", "title", "thumbnail", "uploader", "platform"} or not {"url", "title"} <= set(payload):
            raise ValueError("video URL and title are required")
        url = _url(payload["url"])
        title = _text(payload["title"], 300)
        thumbnail = _url(payload.get("thumbnail", ""), optional=True)
        uploader = _text(payload.get("uploader", ""), 200)
        platform = _text(payload.get("platform", "Video"), 80)
    else:
        raise ValueError("invalid library action")
    with connection.cursor() as cur:
        # Serialize library changes for a single account, including opposing
        # reactions and history cleanup. Other accounts are independent.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("mobster:library:" + account_id,))
        if action == "clear":
            cur.execute("DELETE FROM mobster_library_entry WHERE account_id = %s AND kind = 'history'", (account_id,))
            return {"cleared": True}
        digest = _hash(url)
        key = _public_reaction_key(cur, url) if public_reaction else None
        if action == "remove":
            if key is not None:
                cur.execute("""DELETE FROM mobster_library_entry WHERE account_id=%s AND kind=%s
                           AND (url_hash=%s OR public_reaction_key=%s)""",
                            (account_id, kind, digest, key))
            else:
                cur.execute("DELETE FROM mobster_library_entry WHERE account_id = %s AND kind = %s AND url_hash = %s",
                            (account_id, kind, digest))
            return {"selected": False}
        if kind != "history":
            if key is not None:
                cur.execute("""SELECT count(*), COALESCE(bool_or(url_hash=%s OR public_reaction_key=%s), false)
                               FROM mobster_library_entry WHERE account_id=%s AND kind=%s""",
                            (digest, key, account_id, kind))
            else:
                cur.execute("""SELECT count(*), COALESCE(bool_or(url_hash = %s), false)
                               FROM mobster_library_entry WHERE account_id = %s AND kind = %s""",
                            (digest, account_id, kind))
            count, exists = cur.fetchone()
            if count >= COLLECTION_LIMIT and not exists:
                raise LibraryLimitReached("library collection is full")
        if key is not None:
            # Under the existing account lock, replace just the user's prior
            # published alias/opposite. Unpublished historical rows stay private.
            cur.execute("""DELETE FROM mobster_library_entry WHERE account_id=%s
                AND public_reaction_key=%s AND (kind<>%s OR url_hash<>%s)""",
                (account_id, key, kind, digest))
            cur.execute("""INSERT INTO mobster_library_entry
                   (account_id,kind,url_hash,url,title,thumbnail,uploader,platform,public_reaction_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (account_id,kind,url_hash) DO UPDATE SET
                   url=EXCLUDED.url,title=EXCLUDED.title,thumbnail=EXCLUDED.thumbnail,
                   uploader=EXCLUDED.uploader,platform=EXCLUDED.platform,
                   public_reaction_key=EXCLUDED.public_reaction_key""",
                (account_id,kind,digest,url,title,thumbnail,uploader,platform,key))
        else:
            cur.execute("""INSERT INTO mobster_library_entry
                       (account_id, kind, url_hash, url, title, thumbnail, uploader, platform)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (account_id, kind, url_hash) DO UPDATE SET
                       url = EXCLUDED.url, title = EXCLUDED.title, thumbnail = EXCLUDED.thumbnail,
                       uploader = EXCLUDED.uploader, platform = EXCLUDED.platform,
                       recorded_at = CASE WHEN EXCLUDED.kind = 'history' THEN now()
                                         ELSE mobster_library_entry.recorded_at END""",
                        (account_id, kind, digest, url, title, thumbnail, uploader, platform))
        if kind in {"liked", "disliked"}:
            other = "disliked" if kind == "liked" else "liked"
            cur.execute("DELETE FROM mobster_library_entry WHERE account_id = %s AND kind = %s AND url_hash = %s",
                        (account_id, other, digest))
        elif kind == "history":
            cur.execute("""DELETE FROM mobster_library_entry WHERE account_id = %s AND kind = 'history'
                           AND url_hash IN (SELECT url_hash FROM mobster_library_entry
                               WHERE account_id = %s AND kind = 'history'
                               ORDER BY recorded_at DESC, url_hash DESC OFFSET %s)""",
                        (account_id, account_id, HISTORY_LIMIT))
    return {"selected": True}
