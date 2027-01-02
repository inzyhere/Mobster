"""PostgreSQL persistence for Mobster discovery.

Uses a caller-supplied DB-API connection; no connection string, pool or secret is
read from this module. The API layer owns authentication and transaction scope.
"""
import base64
import hashlib
import hmac
import json
import os
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from .recommendation import service as ranking_service


_UNSET = object()


_ALLOWED_EVENTS = {
    "impression", "watch_start", "watch_duration", "watch_complete", "replay",
    "like", "unlike", "dislike", "undislike", "save", "unsave",
    "image_open", "image_view_duration", "image_zoom", "image_close",
    "text_open", "text_view_duration", "text_expand",
    "swipe_away", "not_interested", "undo_not_interested", "share", "satisfied",
}


class FeedRepositoryError(Exception):
    pass


class InvalidFeedSession(FeedRepositoryError):
    pass


class InvalidFeedCursor(FeedRepositoryError):
    pass


class IdempotencyConflict(FeedRepositoryError):
    pass


class ModeratorAccessDenied(FeedRepositoryError):
    pass


def _iso(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def recent_ranking_events_query(account_id, session_id, surface):
    """Use the existing ordered account/session indexes for bounded recall.

    Account and anonymous-session rows are disjoint. Keep the latest 500
    across both lanes, including the original chronological tie-break.
    Music uses its existing partial indexes; other surfaces retain all events.
    """
    fields = ("event_id, content_id, event_type, occurred_at, "
              "watched_duration_ms, active_duration_ms, position, surface")
    columns = fields + ", event_row_id"
    order = " ORDER BY occurred_at DESC, event_row_id DESC LIMIT 500"
    music = " AND surface = 'music'" if surface == "music" else ""
    lanes, params = [], []
    if account_id is not None:
        lanes.append("SELECT " + columns + " FROM feed_event WHERE account_id = %s" + music + order)
        params.append(account_id)
    if session_id is not None:
        lanes.append("SELECT " + columns + " FROM feed_event WHERE account_id IS NULL"
                     " AND feed_session_id = %s" + music + order)
        params.append(session_id)
    if not lanes:
        return None, ()
    if len(lanes) == 1:
        recent = lanes[0]
    else:
        recent = "SELECT " + columns + " FROM (" + " UNION ALL ".join(
            "(" + lane + ")" for lane in lanes) + ") AS combined" + order
    return ("SELECT " + fields + " FROM (" + recent + ") AS recent"
            " ORDER BY occurred_at ASC, event_row_id ASC"), tuple(params)


def bounded_candidate_topics_query(query, *, music_search=False):
    """Hydrate topics only for the already selected, bounded candidate window.

    Content, account and social-post joins are unique by primary key. Topic
    eligibility/search predicates stay inside selection; only output aggregation
    moves outside LIMIT. Preserve positional row and relevance-cursor contracts.
    """
    projection = """COALESCE(array_agg(DISTINCT t.canonical_keyword)
                                   FILTER (WHERE t.topic_id IS NOT NULL), ARRAY[]::text[]) AS topics,
                          COALESCE(array_agg(DISTINCT cit.topic_id)
                                   FILTER (WHERE cit.topic_id IS NOT NULL), ARRAY[]::uuid[]) AS topic_ids,
                          """
    group = "GROUP BY c.content_id, a.username, sp.attachment_content_id"
    if music_search:
        group += ", search_rank.tier"
    replacements = (
        (projection, ""),
        ("LEFT JOIN content_item_topic cit ON cit.content_id = c.content_id\n                   LEFT JOIN content_topic t ON t.topic_id = cit.topic_id\n                   ", ""),
        (group, ""),
    )
    for old, new in replacements:
        if query.count(old) != 1:
            raise RuntimeError("bounded candidate query contract changed")
        query = query.replace(old, new)
    tier_column = ", selected.tier" if music_search else ""
    order = "selected.tier DESC, " if music_search else ""
    return """WITH selected AS MATERIALIZED (""" + query + """)
        SELECT selected.content_id, selected.creator_account_id, selected.username,
               selected.source_type, selected.media_type, selected.mime_type, selected.title,
               selected.body_text, selected.language, selected.duration_ms, selected.has_thumbnail,
               selected.view_count, selected.content_quality_score, selected.playability_score,
               selected.is_short, selected.published_at, topics.names, topics.ids,
               selected.attachment_content_id""" + tier_column + """
        FROM selected
        CROSS JOIN LATERAL (
            SELECT COALESCE(array_agg(DISTINCT t.canonical_keyword)
                       FILTER (WHERE t.topic_id IS NOT NULL), ARRAY[]::text[]) AS names,
                   COALESCE(array_agg(DISTINCT cit.topic_id), ARRAY[]::uuid[]) AS ids
            FROM content_item_topic cit
            LEFT JOIN content_topic t ON t.topic_id = cit.topic_id
            WHERE cit.content_id = selected.content_id
        ) topics
        ORDER BY """ + order + "selected.published_at DESC, selected.content_id DESC"


class PostgresFeedRepository:
    """Persistence adapter. The caller owns commit/rollback and connection lifetime."""

    def __init__(self, connection, cursor_secret):
        if connection is None:
            raise ValueError("database connection is required")
        if not isinstance(cursor_secret, (bytes, bytearray)) or len(cursor_secret) < 32:
            raise ValueError("cursor_secret must contain at least 32 random bytes")
        self.connection = connection
        self.cursor_secret = bytes(cursor_secret)

    def issue_feed_session(self, account_id=None, ttl_seconds=86400):
        if not 60 <= int(ttl_seconds) <= 604800:
            raise ValueError("feed session lifetime must be 60 seconds to 7 days")
        token = secrets.token_urlsafe(32)
        session_id = str(uuid.uuid4())
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        with self.connection.cursor() as cur:
            if account_id is None:
                cur.execute(
                    """INSERT INTO feed_session
                       (feed_session_id, account_id, token_sha256, expires_at)
                       VALUES (%s, %s, %s, now() + (%s * interval '1 second'))""",
                    (session_id, account_id, digest, int(ttl_seconds)),
                )
            else:
                # Account-bound feed credentials are not an alternative to an
                # active native account. Keep anonymous issuance unchanged.
                cur.execute(
                    """INSERT INTO feed_session
                       (feed_session_id, account_id, token_sha256, expires_at)
                       SELECT %s, a.account_id, %s, now() + (%s * interval '1 second')
                       FROM fluxhub_account a WHERE a.account_id=%s AND a.account_status='active'""",
                    (session_id, digest, int(ttl_seconds), account_id),
                )
                if cur.rowcount != 1:
                    raise InvalidFeedSession("account unavailable")
        return {"feedSessionId": session_id, "feedSessionToken": token,
                "expiresInSeconds": int(ttl_seconds)}

    def _resolve_session(self, token):
        if not isinstance(token, str) or not 20 <= len(token) <= 256:
            raise InvalidFeedSession("invalid feed session")
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT f.feed_session_id, f.account_id
                   FROM feed_session f
                   WHERE f.token_sha256 = %s AND f.revoked_at IS NULL AND f.expires_at > now()
                   AND (f.account_id IS NULL OR EXISTS (
                       SELECT 1 FROM fluxhub_account a WHERE a.account_id=f.account_id AND a.account_status='active'))""",
                (digest,),
            )
            row = cur.fetchone()
        if not row:
            raise InvalidFeedSession("expired or invalid feed session")
        # psycopg may return UUID objects while the API auth adapter returns strings.
        # Normalize before enforcing account/session binding comparisons.
        return str(row[0]), str(row[1]) if row[1] is not None else None

    def ingest_events(self, feed_session_token, events, *, account_id=_UNSET, expected_account_id=_UNSET):
        if account_id is not _UNSET and expected_account_id is not _UNSET:
            raise ValueError("supply only one expected account argument")
        if expected_account_id is not _UNSET:
            account_id = expected_account_id
        if not isinstance(events, list) or not 1 <= len(events) <= 100:
            raise ValueError("events must contain 1 to 100 items")
        session_id, session_account_id = self._resolve_session(feed_session_token)
        if account_id is not _UNSET and session_account_id != account_id:
            raise InvalidFeedSession("feed session account mismatch")
        account_id = session_account_id
        accepted = 0
        with self.connection.cursor() as cur:
            for event in events:
                if not isinstance(event, dict):
                    continue
                event_id = str(event.get("eventId") or "").strip()
                content_id = str(event.get("contentId") or "").strip()
                event_type = str(event.get("eventType") or "").strip().lower()
                if not 8 <= len(event_id) <= 128 or event_type not in _ALLOWED_EVENTS:
                    continue
                try:
                    uuid.UUID(content_id)
                    occurred_at = datetime.fromisoformat(
                        str(event.get("occurredAt")).replace("Z", "+00:00")
                    )
                    if occurred_at.tzinfo is None:
                        occurred_at = occurred_at.replace(tzinfo=timezone.utc)
                    occurred_at = occurred_at.astimezone(timezone.utc)
                    now = datetime.now(timezone.utc)
                    if occurred_at < now - timedelta(days=90) or occurred_at > now + timedelta(minutes=5):
                        continue
                    watched_ms = min(86400000, max(0, int(event.get("watchedDurationMs") or 0)))
                    active_ms = min(86400000, max(0, int(event.get("activeDurationMs") or 0)))
                    position = min(10000, max(0, int(event.get("position") or 0)))
                    surface = str(event.get("surface") or "home")
                    if surface not in {"home", "topic", "search", "creator", "shorts", "music"}:
                        surface = "home"
                except (ValueError, TypeError, OverflowError):
                    continue
                cur.execute(
                    """INSERT INTO feed_event
                       (feed_session_id, event_id, account_id, content_id, event_type,
                        occurred_at, watched_duration_ms, active_duration_ms, position, surface)
                       SELECT %s, %s, %s, c.content_id, %s, %s, %s, %s, %s, %s
                       FROM content_item c
                       WHERE c.content_id = %s
                         AND (%s <> 'music' OR (c.media_type = 'audio' AND c.source_type = 'catalogue_asset'))
                         AND (
                           (%s IN ('image_open','image_view_duration','image_zoom','image_close')
                            AND c.media_type = 'image')
                           OR (%s IN ('text_open','text_view_duration','text_expand')
                               AND c.media_type = 'text')
                           OR (%s IN ('watch_start','watch_duration','watch_complete','replay')
                               AND c.media_type IN ('video','audio'))
                           OR (%s IN ('impression','like','unlike','dislike','undislike',
                                      'save','unsave','swipe_away','not_interested',
                                      'undo_not_interested','share','satisfied'))
                         )
                         AND EXISTS (
                           SELECT 1 FROM feed_session_item exposure
                           WHERE exposure.feed_session_id = %s
                             AND exposure.content_id = c.content_id
                         )
                       ON CONFLICT (feed_session_id, event_id) DO NOTHING""",
                    (session_id, event_id, account_id, event_type, occurred_at,
                     watched_ms, active_ms, position, surface, content_id, surface,
                     event_type, event_type, event_type, event_type, session_id),
                )
                inserted = cur.rowcount > 0
                accepted += int(inserted)
                if account_id and inserted and surface == "music" and (
                    event_type in {"watch_start", "watch_complete"} or
                    (event_type == "watch_duration" and watched_ms > 0)
                ):
                    cur.execute("""INSERT INTO music_recent_track (account_id, content_id, last_played_at)
                        SELECT %s, content_id, %s FROM content_item
                        WHERE content_id = %s AND media_type = 'audio' AND source_type = 'catalogue_asset'
                        ON CONFLICT (account_id, content_id) DO UPDATE
                        SET last_played_at = GREATEST(music_recent_track.last_played_at, EXCLUDED.last_played_at)""",
                        (account_id, occurred_at, content_id))
                if account_id and inserted:
                    feedback = {
                        "like": ("like", True), "unlike": ("like", False),
                        "dislike": ("dislike", True), "undislike": ("dislike", False),
                        "save": ("save", True), "unsave": ("save", False),
                        "not_interested": ("not_interested", True),
                        "undo_not_interested": ("not_interested", False),
                    }.get(event_type)
                    if feedback:
                        feedback_type, is_active = feedback
                        cur.execute(
                            """INSERT INTO feed_item_feedback
                               (account_id, content_id, feedback_type, is_active, last_event_at)
                               VALUES (%s, %s, %s, %s, %s)
                               ON CONFLICT (account_id, content_id, feedback_type)
                               DO UPDATE SET is_active = EXCLUDED.is_active,
                                             last_event_at = EXCLUDED.last_event_at,
                                             updated_at = now()
                               WHERE EXCLUDED.last_event_at >= feed_item_feedback.last_event_at""",
                            (account_id, content_id, feedback_type, is_active, occurred_at),
                        )
        return {"accepted": accepted, "received": len(events)}

    def get_feedback_state(self, feed_session_token, content_ids, *, expected_account_id=_UNSET):
        """Read feedback only for content already served in this feed session."""
        if not isinstance(content_ids, list) or not 1 <= len(content_ids) <= 100:
            raise ValueError("content_ids must contain 1 to 100 IDs")
        normalized = []
        for value in content_ids:
            try:
                normalized.append(str(uuid.UUID(str(value))))
            except (ValueError, TypeError, AttributeError):
                raise ValueError("content_ids must contain valid UUIDs")
        normalized = list(dict.fromkeys(normalized))
        session_id, session_account_id = self._resolve_session(feed_session_token)
        if expected_account_id is not _UNSET and session_account_id != expected_account_id:
            raise InvalidFeedSession("feed session account mismatch")
        states = {
            content_id: {"contentId": content_id, "liked": False, "disliked": False,
                         "saved": False, "notInterested": False}
            for content_id in normalized
        }
        with self.connection.cursor() as cur:
            if session_account_id:
                cur.execute(
                    """SELECT f.content_id, f.feedback_type, f.is_active
                       FROM feed_item_feedback f
                       JOIN feed_session_item exposure
                         ON exposure.feed_session_id = %s
                        AND exposure.content_id = f.content_id
                       WHERE f.account_id = %s AND f.content_id = ANY(%s::uuid[])
                         AND f.feedback_type IN ('like','dislike','save','not_interested')""",
                    (session_id, session_account_id, normalized),
                )
            else:
                cur.execute(
                    """SELECT DISTINCT ON (mapped.content_id, mapped.feedback_type)
                              mapped.content_id, mapped.feedback_type, mapped.is_active
                       FROM (
                         SELECT e.content_id,
                                CASE e.event_type
                                  WHEN 'like' THEN 'like' WHEN 'unlike' THEN 'like'
                                  WHEN 'dislike' THEN 'dislike' WHEN 'undislike' THEN 'dislike'
                                  WHEN 'save' THEN 'save' WHEN 'unsave' THEN 'save'
                                  WHEN 'not_interested' THEN 'not_interested'
                                  WHEN 'undo_not_interested' THEN 'not_interested'
                                END AS feedback_type,
                                CASE WHEN e.event_type IN ('like','dislike','save','not_interested')
                                     THEN TRUE ELSE FALSE END AS is_active,
                                e.occurred_at, e.event_row_id
                         FROM feed_event e
                         JOIN feed_session_item exposure
                           ON exposure.feed_session_id = e.feed_session_id
                          AND exposure.content_id = e.content_id
                         WHERE e.feed_session_id = %s
                           AND e.content_id = ANY(%s::uuid[])
                           AND e.event_type IN ('like','unlike','dislike','undislike',
                                                'save','unsave','not_interested','undo_not_interested')
                       ) mapped
                       ORDER BY mapped.content_id, mapped.feedback_type,
                                mapped.occurred_at DESC, mapped.event_row_id DESC""",
                    (session_id, normalized),
                )
            rows = cur.fetchall()
        field_names = {
            "like": "liked", "dislike": "disliked",
            "save": "saved", "not_interested": "notInterested",
        }
        for content_id, feedback_type, is_active in rows:
            state_field = field_names.get(feedback_type)
            key = str(content_id)
            if state_field and key in states:
                states[key][state_field] = bool(is_active)
        return {"items": list(states.values())}

    def create_social_post(self, creator_account_id, *, idempotency_key, post_type, body="", attachment_content_id=None, visibility="public", attachment_content_ids=None):
        """Publish new posts immediately; uploaded attachments must already be eligible.

        New text and captions are accepted under the publish-on-submit policy.
        Reports, moderator removal, blocks, and owner withdrawal remain available.
        Historical pending posts are not silently approved by this operation.
        """
        try:
            creator_id = str(uuid.UUID(str(creator_account_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("authenticated creator account is required")
        if not isinstance(idempotency_key, str) or not 16 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency-Key must be 16 to 128 characters")
        if post_type not in {"text", "image", "video", "audio"}:
            raise ValueError("unsupported social post type")
        if visibility not in {"public", "followers", "private"}:
            raise ValueError("unsupported post visibility")
        if not isinstance(body, str) or len(body) > 10000:
            raise ValueError("post body must be at most 10000 characters")
        body = body.strip()
        extras = []
        if attachment_content_ids is not None:
            if (post_type not in {"image","video"} or visibility != "public" or attachment_content_id is not None
                    or not isinstance(attachment_content_ids, list) or not 1 <= len(attachment_content_ids) <= 10):
                raise ValueError("expected one to ten public photo or video IDs")
            ids = [str(uuid.UUID(str(value))) for value in attachment_content_ids]
            if len(set(ids)) != len(ids):
                raise ValueError("duplicate attachment")
            attachment_content_id, *extras = ids
        if post_type == "text":
            if not body or attachment_content_id is not None:
                raise ValueError("text posts require body text and no attachment")
        else:
            if not attachment_content_id:
                raise ValueError("media posts require an uploaded attachment")
            try:
                attachment_content_id = str(uuid.UUID(str(attachment_content_id)))
            except (ValueError, TypeError, AttributeError):
                raise ValueError("invalid attachment content ID")

        request_digest = hashlib.sha256(json.dumps({
            "postType": post_type,
            **({"attachmentContentIds": ids} if extras else {}),
            "body": body,
            "attachmentContentId": attachment_content_id,
            "visibility": visibility,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).digest()
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (creator_id + ":" + idempotency_key,),
            )
            cur.execute(
                """SELECT i.request_sha256, sp.post_id, sp.post_type, sp.body_text,
                          sp.attachment_content_id, sp.visibility, sp.publication_state,
                          ci.rights_state, ci.moderation_state, sp.created_at, sp.updated_at
                   FROM social_post_idempotency i
                   JOIN social_post sp ON sp.post_id = i.post_id
                   JOIN content_item ci ON ci.content_id = sp.post_id
                   WHERE i.creator_account_id = %s AND i.idempotency_key = %s""",
                (creator_id, idempotency_key),
            )
            prior = cur.fetchone()
            if prior:
                if not hmac.compare_digest(bytes(prior[0]), request_digest):
                    raise IdempotencyConflict("Idempotency-Key was already used for a different post")
                return {
                    "postId": str(prior[1]), "creatorId": creator_id, "authorId": creator_id,
                    "postType": prior[2], "body": prior[3],
                    **({"attachmentContentIds": ids} if extras else {}),
                    "attachmentContentId": str(prior[4]) if prior[4] else None,
                    "visibility": prior[5], "publicationState": prior[6],
                    "rightsState": prior[7], "moderationState": prior[8],
                    "createdAt": _iso(prior[9]), "updatedAt": _iso(prior[10]),
                }

        post_id = str(uuid.uuid4())
        media_type = post_type
        title = (body[:300] if body else {
            "image": "Image post", "video": "Video post", "audio": "Audio post"
        }[post_type])
        content_visibility = {
            "public": "public", "followers": "unlisted", "private": "private"
        }[visibility]
        with self.connection.cursor() as cur:
            if attachment_content_id is not None:
                # Lock the complete set before any visible write. Stable lock order
                # avoids deadlocks when concurrent requests reuse the same assets.
                ordered = [attachment_content_id, *extras]
                cur.execute("""SELECT media_type, mime_type, duration_ms, safety_state, is_short,
                                      content_id, post_job
                       FROM content_item
                       WHERE content_id = ANY(%s::uuid[]) AND creator_account_id = %s
                         AND source_type = 'catalogue_asset'
                         AND rights_state = 'cleared' AND moderation_state = 'approved'
                         AND safety_state IN ('clean','unscanned')
                         AND availability_state = 'available' AND deleted_at IS NULL
                         AND NOT EXISTS (
                              SELECT 1 FROM content_asset_rights_declaration d
                              WHERE d.content_id=content_item.content_id
                              AND d.statement_version='2026-12-27-profile-avatar-self-attested'
                              AND d.review_state='self_attested')
                         AND ((post_job IS NULL AND publication_state='published'
                              AND (%s <> 'public' OR visibility = 'public'))
                           OR (post_job::text=%s AND publication_state='draft' AND %s='public'))
                       ORDER BY content_id FOR UPDATE""",
                    (ordered, creator_id, visibility, idempotency_key, visibility))
                assets = {str(row[5]): row for row in cur.fetchall()}
                if len(assets) != len(ordered) or any(assets[key][0] not in {"image", "video"} for key in extras):
                    raise ValueError("attachment unavailable")
                asset = assets[attachment_content_id]
                expected = "audio" if post_type == "audio" else post_type
                if asset[0] != expected:
                    raise ValueError("attachment media type does not match post type")
                from .public_media_policy import AUDIO
                if post_type == "audio" and (asset[1] or "").lower() not in AUDIO:
                    raise ValueError("unsupported social audio format")
                mime_type, duration_ms = asset[1], int(asset[2] or 0)
                post_safety = "unscanned" if any(a[3]=="unscanned" for a in assets.values()) else asset[3]
                staged = [key for key, value in assets.items() if value[6]]
                if staged:
                    cur.execute("""UPDATE content_item SET visibility='public', publication_state='published',
                            published_at=now(), updated_at=now()
                        WHERE content_id=ANY(%s::uuid[]) AND post_job::text=%s AND creator_account_id=%s
                          AND publication_state='draft'""", (staged, idempotency_key, creator_id))
                    if cur.rowcount != len(staged):
                        raise ValueError("post transfer changed")
            else:
                mime_type, duration_ms = None, 0
                post_safety = 'clean'

            cur.execute(
                """INSERT INTO content_item
                   (content_id, creator_account_id, source_type, media_type, mime_type,
                    title, body_text, duration_ms, visibility, publication_state,
                    rights_state, moderation_state, safety_state, availability_state,
                    published_at)
                   VALUES (%s, %s, 'social_post', %s, %s, %s, %s, %s, %s,
                           'published', %s, 'approved', %s, 'available', now())""",
                (post_id, creator_id, media_type, mime_type, title, body,
                 duration_ms, content_visibility,
                 'cleared', post_safety),
            )
            cur.execute(
                """INSERT INTO social_post
                   (post_id, creator_account_id, post_type, body_text,
                    attachment_content_id, visibility, extra_image_ids)
                   VALUES (%s, %s, %s, %s, %s, %s, %s::uuid[])
                   RETURNING created_at, updated_at""",
                (post_id, creator_id, post_type, body, attachment_content_id, visibility, extras),
            )
            timestamps = cur.fetchone()
            if post_type == "video" and not extras and len(asset) > 4 and asset[4]:
                cur.execute("UPDATE content_item SET is_short=true WHERE content_id=%s", (post_id,))
            cur.execute(
                """INSERT INTO social_post_idempotency
                   (creator_account_id, idempotency_key, request_sha256, post_id)
                   VALUES (%s, %s, %s, %s)""",
                (creator_id, idempotency_key, request_digest, post_id),
            )
        created_at = _iso(timestamps[0]) if timestamps else None
        updated_at = _iso(timestamps[1]) if timestamps else created_at
        return {
            "postId": post_id,
            "creatorId": creator_id,
            "authorId": creator_id,
            "postType": post_type,
            **({"attachmentContentIds": ids} if extras else {}),
            "body": body,
            "attachmentContentId": attachment_content_id,
            "visibility": visibility,
            "publicationState": "published",
            "rightsState": "cleared",
            "moderationState": "approved",
            "createdAt": created_at,
            "updatedAt": updated_at,
        }

    def submit_social_post_rights_declaration(
        self, creator_account_id, post_id, *, idempotency_key, rights_basis,
        rights_detail="", statement_version="2026-12-03", attested=False
    ):
        """Record a creator attestation; never treat the claim as verified clearance."""
        try:
            creator_id = str(uuid.UUID(str(creator_account_id)))
            canonical_post_id = str(uuid.UUID(str(post_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("valid creator and post IDs are required")
        if not isinstance(idempotency_key, str) or not 16 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency-Key must be 16 to 128 characters")
        if rights_basis not in {"original", "licensed", "public_domain", "permission", "other"}:
            raise ValueError("unsupported rights basis")
        if not isinstance(rights_detail, str) or len(rights_detail) > 2000:
            raise ValueError("rights detail must be at most 2000 characters")
        rights_detail = rights_detail.strip()
        if not isinstance(statement_version, str) or not 1 <= len(statement_version) <= 64:
            raise ValueError("invalid rights statement version")
        if attested is not True:
            raise ValueError("explicit rights attestation is required")

        request_digest = hashlib.sha256(json.dumps({
            "postId": canonical_post_id,
            "rightsBasis": rights_basis,
            "rightsDetail": rights_detail,
            "statementVersion": statement_version,
            "attested": True,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).digest()
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (creator_id + ":rights:" + idempotency_key,),
            )
            cur.execute(
                """SELECT declaration_id, request_sha256, declaration_version,
                          rights_basis, rights_detail, statement_version, review_state,
                          submitted_at
                   FROM social_post_rights_declaration
                   WHERE creator_account_id = %s AND idempotency_key = %s""",
                (creator_id, idempotency_key),
            )
            prior = cur.fetchone()
            if prior:
                if not hmac.compare_digest(bytes(prior[1]), request_digest):
                    raise IdempotencyConflict(
                        "Idempotency-Key was already used for a different rights declaration"
                    )
                return {
                    "declarationId": str(prior[0]),
                    "postId": canonical_post_id,
                    "declarationVersion": prior[2],
                    "rightsBasis": prior[3],
                    "rightsDetail": prior[4],
                    "statementVersion": prior[5],
                    "reviewState": prior[6],
                    "submittedAt": _iso(prior[7]),
                }
            cur.execute(
                """SELECT sp.post_type, ci.rights_state
                   FROM social_post sp
                   JOIN content_item ci ON ci.content_id = sp.post_id
                   WHERE sp.post_id = %s AND sp.creator_account_id = %s
                     AND sp.publication_state = 'published'""",
                (canonical_post_id, creator_id),
            )
            post = cur.fetchone()
            if not post:
                raise ValueError("post does not exist or is not owned by this creator")
            if post[0] != "text" or post[1] != "pending":
                raise ValueError("rights declarations are currently required only for text posts pending rights review")
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("rights-post:" + canonical_post_id,),
            )
            cur.execute(
                """SELECT COALESCE(MAX(declaration_version), 0) + 1
                   FROM social_post_rights_declaration
                   WHERE post_id = %s""",
                (canonical_post_id,),
            )
            declaration_version = cur.fetchone()[0]
            declaration_id = str(uuid.uuid4())
            cur.execute(
                """INSERT INTO social_post_rights_declaration
                   (declaration_id, post_id, creator_account_id, declaration_version,
                    rights_basis, rights_detail, statement_version, attested,
                    idempotency_key, request_sha256)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s)
                   RETURNING submitted_at""",
                (declaration_id, canonical_post_id, creator_id, declaration_version,
                 rights_basis, rights_detail, statement_version, idempotency_key,
                 request_digest),
            )
            submitted_at = cur.fetchone()[0]
        return {
            "declarationId": declaration_id,
            "postId": canonical_post_id,
            "declarationVersion": declaration_version,
            "rightsBasis": rights_basis,
            "rightsDetail": rights_detail,
            "statementVersion": statement_version,
            "reviewState": "pending",
            "submittedAt": _iso(submitted_at),
        }

    def review_social_post_rights_declaration(
        self, reviewer_account_id, declaration_id, *, decision, review_note=""
    ):
        """Apply a moderator-reviewed rights decision; creator claims alone never clear rights."""
        try:
            reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
            canonical_declaration_id = str(uuid.UUID(str(declaration_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("valid reviewer and declaration IDs are required")
        if decision not in {"accepted", "rejected"}:
            raise ValueError("decision must be accepted or rejected")
        if not isinstance(review_note, str) or len(review_note) > 2000:
            raise ValueError("review note must be at most 2000 characters")
        review_note = review_note.strip()

        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT 1 FROM fluxhub_moderator
                   WHERE account_id = %s AND active = TRUE AND can_review_rights = TRUE""",
                (reviewer_id,),
            )
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review rights declarations")
            cur.execute(
                """SELECT d.post_id, d.creator_account_id, d.review_state
                   FROM social_post_rights_declaration d
                   WHERE d.declaration_id = %s
                   FOR UPDATE""",
                (canonical_declaration_id,),
            )
            declaration = cur.fetchone()
            if not declaration:
                raise ValueError("rights declaration not found")
            post_id, creator_id, review_state = declaration
            if str(creator_id) == reviewer_id:
                raise ModeratorAccessDenied("creators cannot review their own rights declarations")
            if review_state != "pending":
                raise ValueError("rights declaration has already been reviewed")
            cur.execute(
                """UPDATE social_post_rights_declaration
                   SET review_state = %s, reviewed_at = now(),
                       reviewer_account_id = %s, review_note = %s
                   WHERE declaration_id = %s AND review_state = 'pending'""",
                (decision, reviewer_id, review_note, canonical_declaration_id),
            )
            if cur.rowcount != 1:
                raise ValueError("rights declaration is no longer pending")
            cur.execute(
                """UPDATE content_item
                   SET rights_state = %s, updated_at = now()
                   WHERE content_id = %s AND source_type = 'social_post'
                     AND rights_state = 'pending'""",
                ("cleared" if decision == "accepted" else "restricted", post_id),
            )
            if cur.rowcount != 1:
                raise ValueError("post rights state is no longer pending")
            cur.execute(
                """SELECT reviewed_at FROM social_post_rights_declaration
                   WHERE declaration_id = %s""",
                (canonical_declaration_id,),
            )
            reviewed_at = cur.fetchone()[0]
        return {
            "declarationId": canonical_declaration_id,
            "postId": str(post_id),
            "reviewState": decision,
            "rightsState": "cleared" if decision == "accepted" else "restricted",
            "reviewerAccountId": reviewer_id,
            "reviewedAt": _iso(reviewed_at),
        }

    def list_pending_social_post_rights_declarations(self, reviewer_account_id, *, limit=25):
        """Return the oldest pending declarations to an authorized rights reviewer."""
        try:
            reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("valid reviewer account ID is required")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT 1 FROM fluxhub_moderator
                   WHERE account_id = %s AND active = TRUE AND can_review_rights = TRUE""",
                (reviewer_id,),
            )
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review rights declarations")
            cur.execute(
                """SELECT d.declaration_id, d.post_id, d.creator_account_id,
                          a.username, d.declaration_version, d.rights_basis,
                          d.rights_detail, d.statement_version, d.submitted_at
                   FROM social_post_rights_declaration d
                   JOIN fluxhub_account a ON a.account_id = d.creator_account_id
                   WHERE d.review_state = 'pending'
                   ORDER BY d.submitted_at ASC, d.declaration_id ASC
                   LIMIT %s""",
                (limit,),
            )
            rows = cur.fetchall()
        return {
            "items": [
                {
                    "declarationId": str(row[0]),
                    "postId": str(row[1]),
                    "creatorId": str(row[2]),
                    "creatorUsername": row[3],
                    "declarationVersion": row[4],
                    "rightsBasis": row[5],
                    "rightsDetail": row[6],
                    "statementVersion": row[7],
                    "submittedAt": _iso(row[8]),
                }
                for row in rows
            ]
        }

    def list_pending_social_post_moderation(self, reviewer_account_id, *, limit=25):
        """Return oldest pending social posts to an authorized content moderator."""
        try:
            reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("valid reviewer account ID is required")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT 1 FROM fluxhub_moderator
                   WHERE account_id = %s AND active = TRUE AND can_review_content = TRUE""",
                (reviewer_id,),
            )
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review social content")
            cur.execute(
                """SELECT c.content_id, c.creator_account_id, a.username,
                          sp.post_type, sp.body_text, sp.attachment_content_id,
                          sp.visibility, c.rights_state, c.created_at
                   FROM content_item c
                   JOIN social_post sp ON sp.post_id = c.content_id
                   JOIN fluxhub_account a ON a.account_id = c.creator_account_id
                   WHERE c.source_type = 'social_post'
                     AND c.moderation_state = 'pending'
                     AND c.publication_state = 'published'
                     AND c.deleted_at IS NULL
                   ORDER BY c.created_at ASC, c.content_id ASC
                   LIMIT %s""",
                (limit,),
            )
            rows = cur.fetchall()
        return {
            "items": [
                {
                    "postId": str(row[0]),
                    "creatorId": str(row[1]),
                    "creatorUsername": row[2],
                    "postType": row[3],
                    "body": row[4],
                    "attachmentContentId": str(row[5]) if row[5] else None,
                    "visibility": row[6],
                    "rightsState": row[7],
                    "createdAt": _iso(row[8]),
                }
                for row in rows
            ]
        }

    def review_social_post_moderation(
        self, reviewer_account_id, post_id, *, decision, review_note=""
    ):
        """Record an independent content decision; removal also withdraws the post."""
        try:
            reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
            canonical_post_id = str(uuid.UUID(str(post_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("valid reviewer and post IDs are required")
        if decision not in {"approved", "limited", "removed"}:
            raise ValueError("decision must be approved, limited or removed")
        if not isinstance(review_note, str) or len(review_note) > 2000:
            raise ValueError("review note must be at most 2000 characters")
        review_note = review_note.strip()
        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT 1 FROM fluxhub_moderator
                   WHERE account_id = %s AND active = TRUE AND can_review_content = TRUE""",
                (reviewer_id,),
            )
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review social content")
            cur.execute(
                """SELECT c.creator_account_id, c.moderation_state
                   FROM content_item c
                   JOIN social_post sp ON sp.post_id = c.content_id
                   WHERE c.content_id = %s AND c.source_type = 'social_post'
                     AND c.publication_state = 'published'
                   FOR UPDATE OF c, sp""",
                (canonical_post_id,),
            )
            post = cur.fetchone()
            if not post:
                raise ValueError("social post not found or already withdrawn")
            creator_id, moderation_state = post
            if str(creator_id) == reviewer_id:
                raise ModeratorAccessDenied("creators cannot review their own social posts")
            if moderation_state != "pending":
                raise ValueError("social post has already received a moderation decision")
            review_id = str(uuid.uuid4())
            cur.execute(
                """INSERT INTO social_post_moderation_review
                   (review_id, post_id, creator_account_id, reviewer_account_id,
                    decision, review_note)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   RETURNING reviewed_at""",
                (review_id, canonical_post_id, creator_id, reviewer_id, decision, review_note),
            )
            reviewed_at = cur.fetchone()[0]
            cur.execute(
                """UPDATE content_item
                   SET moderation_state = %s,
                       publication_state = CASE WHEN %s = 'removed' THEN 'removed' ELSE publication_state END,
                       updated_at = now()
                   WHERE content_id = %s AND moderation_state = 'pending'""",
                (decision, decision, canonical_post_id),
            )
            if cur.rowcount != 1:
                raise ValueError("social post moderation state changed concurrently")
            if decision == "removed":
                cur.execute(
                    """UPDATE social_post
                       SET publication_state = 'withdrawn', withdrawn_at = now(),
                           updated_at = now()
                       WHERE post_id = %s AND publication_state = 'published'""",
                    (canonical_post_id,),
                )
                if cur.rowcount != 1:
                    raise ValueError("social post withdrawal state changed concurrently")
        return {
            "reviewId": review_id,
            "postId": canonical_post_id,
            "moderationState": decision,
            "publicationState": "withdrawn" if decision == "removed" else "published",
            "reviewerAccountId": reviewer_id,
            "reviewedAt": _iso(reviewed_at),
        }

    def submit_asset_rights_declaration(
        self, creator_account_id, content_id, *, idempotency_key, rights_basis,
        rights_detail="", statement_version="2026-12-03", attested=False
    ):
        """Immutable creator claim for a catalogue asset; never grants clearance."""
        try:
            creator_id = str(uuid.UUID(str(creator_account_id)))
            asset_id = str(uuid.UUID(str(content_id)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError("valid creator and content IDs are required")
        if not isinstance(idempotency_key, str) or not 16 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency-Key must be 16 to 128 characters")
        if rights_basis not in {"owns", "authorized", "licensed", "public_domain", "permission", "disputed", "unknown", "other"}:
            raise ValueError("unsupported rights basis")
        if not isinstance(rights_detail, str) or len(rights_detail) > 2000:
            raise ValueError("rights detail must be at most 2000 characters")
        if not isinstance(statement_version, str) or not 1 <= len(statement_version) <= 64:
            raise ValueError("invalid rights statement version")
        if attested is not True:
            raise ValueError("explicit rights attestation is required")
        rights_detail = rights_detail.strip()
        digest = hashlib.sha256(json.dumps({
            "contentId": asset_id, "rightsBasis": rights_basis,
            "rightsDetail": rights_detail, "statementVersion": statement_version,
            "attested": True,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).digest()
        with self.connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        (creator_id + ":asset-rights:" + idempotency_key,))
            cur.execute(
                """SELECT declaration_id, content_id, request_sha256, declaration_version,
                          rights_basis, rights_detail, statement_version, review_state, submitted_at
                   FROM content_asset_rights_declaration
                   WHERE creator_account_id = %s AND idempotency_key = %s""",
                (creator_id, idempotency_key),
            )
            prior = cur.fetchone()
            if prior:
                if not hmac.compare_digest(bytes(prior[2]), digest):
                    raise IdempotencyConflict("Idempotency-Key was used for a different asset rights declaration")
                return {"declarationId": str(prior[0]), "contentId": str(prior[1]),
                        "declarationVersion": prior[3], "rightsBasis": prior[4],
                        "rightsDetail": prior[5], "statementVersion": prior[6],
                        "reviewState": prior[7], "submittedAt": _iso(prior[8]),
                        "replayed": True}
            cur.execute(
                """SELECT rights_state FROM content_item
                   WHERE content_id = %s AND creator_account_id = %s
                     AND source_type = 'catalogue_asset' AND publication_state = 'draft'
                     AND deleted_at IS NULL FOR UPDATE""",
                (asset_id, creator_id),
            )
            asset = cur.fetchone()
            if not asset:
                raise ValueError("owned draft catalogue asset not found")
            if asset[0] != "pending":
                raise ValueError("asset rights are no longer pending")
            cur.execute(
                """SELECT 1 FROM content_asset_rights_declaration
                   WHERE content_id=%s AND review_state='pending' LIMIT 1""",
                (asset_id,))
            if cur.fetchone():
                raise ValueError("an asset rights declaration is already awaiting review")
            cur.execute(
                """SELECT COALESCE(MAX(declaration_version), 0) + 1
                   FROM content_asset_rights_declaration WHERE content_id = %s""",
                (asset_id,),
            )
            version = cur.fetchone()[0]
            declaration_id = str(uuid.uuid4())
            cur.execute(
                """INSERT INTO content_asset_rights_declaration
                   (declaration_id, content_id, creator_account_id, declaration_version,
                    rights_basis, rights_detail, statement_version, attested,
                    idempotency_key, request_sha256)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,TRUE,%s,%s)
                   RETURNING submitted_at""",
                (declaration_id, asset_id, creator_id, version, rights_basis,
                 rights_detail, statement_version, idempotency_key, digest),
            )
            submitted_at = cur.fetchone()[0]
        return {"declarationId": declaration_id, "contentId": asset_id,
                "declarationVersion": version, "rightsBasis": rights_basis,
                "rightsDetail": rights_detail, "statementVersion": statement_version,
                "reviewState": "pending", "submittedAt": _iso(submitted_at),
                "replayed": False}

    def list_pending_asset_rights_declarations(self, reviewer_account_id, *, limit=25):
        reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        with self.connection.cursor() as cur:
            cur.execute("""SELECT 1 FROM fluxhub_moderator
                           WHERE account_id=%s AND active=TRUE AND can_review_rights=TRUE""",
                         (reviewer_id,))
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review rights declarations")
            cur.execute(
                """SELECT d.declaration_id,d.content_id,d.creator_account_id,a.username,
                          d.declaration_version,d.rights_basis,d.rights_detail,
                          d.statement_version,d.submitted_at
                   FROM content_asset_rights_declaration d
                   JOIN fluxhub_account a ON a.account_id=d.creator_account_id
                   WHERE d.review_state='pending'
                   ORDER BY d.submitted_at,d.declaration_id LIMIT %s""", (limit,))
            rows = cur.fetchall()
        return {"items": [{"declarationId":str(x[0]),"contentId":str(x[1]),
            "creatorId":str(x[2]),"creatorUsername":x[3],"declarationVersion":x[4],
            "rightsBasis":x[5],"rightsDetail":x[6],"statementVersion":x[7],
            "submittedAt":_iso(x[8])} for x in rows]}

    def review_asset_rights_declaration(self, reviewer_account_id, declaration_id, *, decision, review_note=""):
        reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
        declaration_id = str(uuid.UUID(str(declaration_id)))
        if decision not in {"accepted", "rejected"}:
            raise ValueError("decision must be accepted or rejected")
        if not isinstance(review_note, str) or len(review_note) > 2000:
            raise ValueError("review note must be at most 2000 characters")
        with self.connection.cursor() as cur:
            cur.execute("""SELECT 1 FROM fluxhub_moderator
                           WHERE account_id=%s AND active=TRUE AND can_review_rights=TRUE""",
                         (reviewer_id,))
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review rights declarations")
            cur.execute(
                """SELECT d.content_id,d.creator_account_id,d.review_state
                   FROM content_asset_rights_declaration d
                   WHERE d.declaration_id=%s FOR UPDATE""", (declaration_id,))
            row = cur.fetchone()
            if not row:
                raise ValueError("asset rights declaration not found")
            content_id, creator_id, state = row
            if str(creator_id) == reviewer_id:
                raise ModeratorAccessDenied("creators cannot review their own asset rights")
            if state != "pending":
                raise ValueError("asset rights declaration has already been reviewed")
            cur.execute(
                """UPDATE content_asset_rights_declaration
                   SET review_state=%s,reviewed_at=now(),reviewer_account_id=%s,review_note=%s
                   WHERE declaration_id=%s AND review_state='pending'""",
                (decision, reviewer_id, review_note.strip(), declaration_id))
            if cur.rowcount != 1:
                raise ValueError("asset rights declaration changed concurrently")
            cur.execute(
                """UPDATE content_item SET rights_state=%s,updated_at=now()
                   WHERE content_id=%s AND source_type='catalogue_asset' AND rights_state='pending'""",
                ("cleared" if decision == "accepted" else "restricted", content_id))
            if cur.rowcount != 1:
                raise ValueError("asset rights state is no longer pending")
            cur.execute("SELECT reviewed_at FROM content_asset_rights_declaration WHERE declaration_id=%s",
                        (declaration_id,))
            reviewed_at = cur.fetchone()[0]
        return {"declarationId":declaration_id,"contentId":str(content_id),
                "reviewState":decision,"rightsState":"cleared" if decision=="accepted" else "restricted",
                "reviewerAccountId":reviewer_id,"reviewedAt":_iso(reviewed_at)}

    def list_pending_asset_moderation(self, reviewer_account_id, *, limit=25):
        reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        with self.connection.cursor() as cur:
            cur.execute("""SELECT 1 FROM fluxhub_moderator
                           WHERE account_id=%s AND active=TRUE AND can_review_content=TRUE""",
                         (reviewer_id,))
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review catalogue assets")
            cur.execute(
                """SELECT c.content_id,c.creator_account_id,a.username,c.media_type,c.mime_type,
                          c.title,c.visibility,c.rights_state,c.safety_state,c.created_at
                   FROM content_item c JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                   WHERE c.source_type='catalogue_asset' AND c.publication_state='draft'
                     AND c.moderation_state='pending' AND c.safety_state='clean'
                     AND c.deleted_at IS NULL
                   ORDER BY c.created_at,c.content_id LIMIT %s""", (limit,))
            rows = cur.fetchall()
        return {"items":[{"contentId":str(x[0]),"creatorId":str(x[1]),
            "creatorUsername":x[2],"mediaType":x[3],"mimeType":x[4],"title":x[5],
            "visibility":x[6],"rightsState":x[7],"safetyState":x[8],
            "createdAt":_iso(x[9])} for x in rows]}

    def review_asset_moderation(self, reviewer_account_id, content_id, *, decision, review_note=""):
        reviewer_id = str(uuid.UUID(str(reviewer_account_id)))
        content_id = str(uuid.UUID(str(content_id)))
        if decision not in {"approved", "limited", "removed"}:
            raise ValueError("decision must be approved, limited or removed")
        if not isinstance(review_note, str) or len(review_note) > 2000:
            raise ValueError("review note must be at most 2000 characters")
        with self.connection.cursor() as cur:
            cur.execute("""SELECT 1 FROM fluxhub_moderator
                           WHERE account_id=%s AND active=TRUE AND can_review_content=TRUE""",
                         (reviewer_id,))
            if not cur.fetchone():
                raise ModeratorAccessDenied("account is not authorized to review catalogue assets")
            cur.execute(
                """SELECT creator_account_id,moderation_state,safety_state
                   FROM content_item WHERE content_id=%s AND source_type='catalogue_asset'
                     AND publication_state='draft' AND deleted_at IS NULL FOR UPDATE""",
                (content_id,))
            row = cur.fetchone()
            if not row:
                raise ValueError("draft catalogue asset not found")
            creator_id, state, safety_state = row
            if str(creator_id) == reviewer_id:
                raise ModeratorAccessDenied("creators cannot review their own assets")
            if state != "pending" or safety_state != "clean":
                raise ValueError("asset must be safety-clean and moderation-pending")
            review_id = str(uuid.uuid4())
            cur.execute(
                """INSERT INTO content_asset_moderation_review
                   (review_id,content_id,creator_account_id,reviewer_account_id,decision,review_note)
                   VALUES (%s,%s,%s,%s,%s,%s) RETURNING reviewed_at""",
                (review_id,content_id,creator_id,reviewer_id,decision,review_note.strip()))
            reviewed_at = cur.fetchone()[0]
            cur.execute(
                """UPDATE content_item SET moderation_state=%s,
                       publication_state=CASE WHEN %s='removed' THEN 'removed' ELSE publication_state END,
                       updated_at=now()
                   WHERE content_id=%s AND moderation_state='pending'""",
                (decision,decision,content_id))
            if cur.rowcount != 1:
                raise ValueError("asset moderation state changed concurrently")
        return {"reviewId":review_id,"contentId":content_id,"moderationState":decision,
                "reviewerAccountId":reviewer_id,"reviewedAt":_iso(reviewed_at)}

    def publish_catalogue_asset(self, creator_account_id, content_id, *, idempotency_key, allow_unscanned=False):
        creator_id = str(uuid.UUID(str(creator_account_id)))
        content_id = str(uuid.UUID(str(content_id)))
        if not isinstance(idempotency_key, str) or not 16 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency-Key must be 16 to 128 characters")
        with self.connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        (creator_id + ":publish-asset:" + idempotency_key,))
            request_digest = hashlib.sha256(("publish:" + content_id).encode("utf-8")).digest()
            cur.execute(
                """SELECT content_id,request_sha256 FROM content_asset_publication
                   WHERE creator_account_id=%s AND idempotency_key=%s""",
                (creator_id,idempotency_key))
            prior = cur.fetchone()
            if prior:
                if str(prior[0]) != content_id or not hmac.compare_digest(bytes(prior[1]), request_digest):
                    raise IdempotencyConflict("publication Idempotency-Key was used for a different asset")
                cur.execute("SELECT published_at FROM content_item WHERE content_id=%s", (content_id,))
                published_at = cur.fetchone()[0]
                return {"contentId":content_id,"publicationState":"published",
                        "publishedAt":_iso(published_at),"replayed":True}
            cur.execute(
                """SELECT publication_state,visibility,rights_state,moderation_state,
                          safety_state,availability_state,deleted_at,media_type,title,published_at
                   FROM content_item WHERE content_id=%s AND creator_account_id=%s
                     AND source_type='catalogue_asset' AND post_job IS NULL FOR UPDATE""",
                (content_id,creator_id))
            row = cur.fetchone()
            if not row:
                raise ValueError("owned catalogue asset not found")
            publication,visibility,rights,moderation,safety,availability,deleted,media_type,title,published_at = row
            if publication == "published":
                raise ValueError("asset was already published with another idempotency key")
            if publication != "draft" or deleted is not None:
                raise ValueError("asset is not publishable")
            gates = {"rights":rights,"moderation":moderation,"safety":safety,"availability":availability}
            failed = [key for key,value in gates.items() if value != (
                "cleared" if key=="rights" else "approved" if key=="moderation" else
                "clean" if key=="safety" else "available")
                      and not (key=="safety" and value=="unscanned" and allow_unscanned)]
            if failed:
                raise ValueError("publication gates not satisfied: " + ",".join(failed))
            cur.execute(
                """UPDATE content_item SET publication_state='published',
                       visibility=%s,published_at=now(),updated_at=now()
                   WHERE content_id=%s AND creator_account_id=%s AND publication_state='draft'
                     AND rights_state='cleared' AND moderation_state='approved'
                     AND (safety_state='clean' OR (%s AND safety_state='unscanned')) AND availability_state='available'
                     AND deleted_at IS NULL RETURNING published_at""",
                (visibility,content_id,creator_id,allow_unscanned))
            published = cur.fetchone()
            if not published:
                raise ValueError("asset publication gates changed concurrently")
            cur.execute(
                """INSERT INTO content_asset_publication
                   (content_id,creator_account_id,idempotency_key,request_sha256)
                   VALUES (%s,%s,%s,%s)""",
                (content_id,creator_id,idempotency_key,request_digest))
        return {"contentId":content_id,"publicationState":"published",
                "publishedAt":_iso(published[0]),"replayed":False}

    def get_catalogue_asset_status(self, creator_account_id, content_id):
        """Return only the authenticated owner's asset lifecycle state."""
        creator_id = str(uuid.UUID(str(creator_account_id)))
        content_id = str(uuid.UUID(str(content_id)))
        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT media_type,mime_type,title,visibility,publication_state,
                          rights_state,moderation_state,safety_state,availability_state,
                          created_at,published_at,post_job
                   FROM content_item
                   WHERE content_id=%s AND creator_account_id=%s
                     AND source_type='catalogue_asset' AND deleted_at IS NULL""",
                (content_id,creator_id))
            row = cur.fetchone()
        if not row:
            raise ValueError("owned catalogue asset not found")
        return {
            "contentId":content_id,"mediaType":row[0],"mimeType":row[1],
            "title":row[2],"visibility":row[3],"publicationState":row[4],
            "rightsState":row[5],"moderationState":row[6],"safetyState":row[7],
            "availabilityState":row[8],"createdAt":_iso(row[9]),
            "publishedAt":_iso(row[10]) if row[10] else None,
            "publishable": row[4] == "draft" and row[5] == "cleared"
                and row[6] == "approved" and row[7] == "clean"
                and row[8] == "available" and row[11] is None,
        }

    def _encode_cursor(self, surface, published_at, content_id, topic_id, creator_id,
                       *, pending=None, older=False, injected=None, relevance_tier=None):
        data = {
            "s": surface, "p": _iso(published_at), "i": str(content_id),
            "t": str(topic_id or ""), "c": str(creator_id or ""),
        }
        if relevance_tier is not None:
            if type(relevance_tier) is not int or not 1 <= relevance_tier <= 6:
                raise ValueError("invalid relevance boundary")
            data["r"] = relevance_tier
        if pending:
            # Pack UUIDs to keep the opaque cursor under the HTTP 4096-byte cap.
            if len(pending) > 80:
                raise ValueError("candidate window exceeds cursor capacity")
            data["w"] = base64.urlsafe_b64encode(
                b"".join(uuid.UUID(str(key)).bytes for key in pending)).decode("ascii")
            data["o"] = bool(older)
        if injected:
            if len(injected) > 12:
                raise ValueError("hybrid ledger exceeds cursor capacity")
            data["x"] = base64.urlsafe_b64encode(
                b"".join(uuid.UUID(str(key)).bytes for key in injected)).decode("ascii")
        payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(self.cursor_secret, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(payload + signature).decode("ascii").rstrip("=")

    def _decode_cursor(self, cursor, surface, topic_id, creator_id):
        if not cursor:
            return None
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            payload, signature = raw[:-32], raw[-32:]
            expected = hmac.new(self.cursor_secret, payload, hashlib.sha256).digest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError("signature mismatch")
            data = json.loads(payload.decode("utf-8"))
            if (data.get("s") != surface or data.get("t") != str(topic_id or "")
                    or data.get("c") != str(creator_id or "")):
                raise ValueError("cursor scope mismatch")
            if "r" in data and (type(data["r"]) is not int or not 1 <= data["r"] <= 6):
                raise ValueError("invalid relevance boundary")
            if "w" in data:
                packed = base64.b64decode(data["w"], altchars=b"-_", validate=True)
                if not packed or len(packed) % 16 or len(packed) > 80 * 16 or type(data.get("o")) is not bool:
                    raise ValueError("invalid candidate window")
                data["pending"] = [str(uuid.UUID(bytes=packed[i:i+16])) for i in range(0, len(packed), 16)]
                if len(set(data["pending"])) != len(data["pending"]):
                    raise ValueError("duplicate candidate IDs")
            if "x" in data:
                packed = base64.b64decode(data["x"], altchars=b"-_", validate=True)
                if not packed or len(packed) % 16 or len(packed) > 12 * 16:
                    raise ValueError("invalid hybrid ledger")
                data["injected"] = [str(uuid.UUID(bytes=packed[i:i+16])) for i in range(0, len(packed), 16)]
                if len(set(data["injected"])) != len(data["injected"]):
                    raise ValueError("duplicate hybrid IDs")
            return data
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            raise InvalidFeedCursor("invalid or mismatched feed cursor")

    def list_public_topics(self, *, limit=100):
        """Return the public topic catalogue in a stable order."""
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
            raise ValueError("topic limit must be between 1 and 200")
        with self.connection.cursor() as cur:
            cur.execute(
                """SELECT topic_id, display_label, canonical_keyword
                   FROM content_topic
                   ORDER BY display_label, canonical_keyword
                   LIMIT %s""",
                (limit,),
            )
            rows = cur.fetchall()
        return {
            "items": [
                {
                    "topicId": str(row[0]),
                    "label": row[1],
                    "canonicalKeyword": row[2],
                }
                for row in rows
            ]
        }

    def music_creators(self, account_id, *, limit=30, cursor=None, query=""):
        if not 1 <= limit <= 50 or len(query) > 100:
            raise ValueError("invalid creator query")
        query = query.strip().lower()
        decoded = self._decode_cursor(cursor, "music_creators", query, account_id)
        after = decoded["i"] if decoded else None
        with self.connection.cursor() as cur:
            cur.execute("""SELECT a.account_id, a.username
                FROM fluxhub_account a
                WHERE a.account_status = 'active'
                  AND (%s::uuid IS NULL OR a.account_id > %s::uuid)
                  AND (%s = '' OR strpos(lower(a.username), %s) > 0)
                  AND EXISTS (SELECT 1 FROM content_item c
                    WHERE c.creator_account_id = a.account_id
                      AND c.media_type = 'audio' AND c.source_type = 'catalogue_asset' AND c.post_job IS NULL
                      AND c.visibility = 'public' AND c.publication_state = 'published'
                      AND c.rights_state = 'cleared' AND c.moderation_state = 'approved'
                      AND c.safety_state IN ('clean','unscanned') AND c.availability_state = 'available'
                      AND c.deleted_at IS NULL)
                  AND (%s::uuid IS NULL OR NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                       OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id)))
                ORDER BY a.account_id LIMIT %s""",
                (after, after, query, query, account_id, account_id, account_id, limit + 1))
            rows = cur.fetchall()
        page = rows[:limit]
        return {"items": [{"creatorId": str(row[0]), "creatorName": row[1]} for row in page],
                "nextCursor": self._encode_cursor("music_creators", "", page[-1][0], query, account_id)
                              if len(rows) > limit else None}

    def music_playlists(self, account_id):
        if not account_id:
            raise PermissionError("sign-in required")
        with self.connection.cursor() as cur:
            cur.execute("""SELECT playlist_id, name, updated_at FROM music_playlist
                WHERE account_id = %s ORDER BY updated_at DESC, playlist_id DESC LIMIT 100""", (account_id,))
            return {"items": [{"playlistId": str(row[0]), "name": row[1], "updatedAt": _iso(row[2])}
                              for row in cur.fetchall()]}

    def change_music_playlist(self, account_id, payload, feed_session_token=None):
        if not account_id:
            raise PermissionError("sign-in required")
        if not isinstance(payload, dict):
            raise ValueError("invalid playlist action")
        action = payload.get("action")
        fields = {"create": {"action", "playlistId", "name"}, "rename": {"action", "playlistId", "name"},
                  "delete": {"action", "playlistId"}, "add": {"action", "playlistId", "contentId"},
                  "remove": {"action", "playlistId", "contentId"}}
        if action not in fields or set(payload) != fields[action]:
            raise ValueError("invalid playlist action")
        playlist_id = str(uuid.UUID(str(payload["playlistId"])))
        if action in {"create", "rename"}:
            name = payload["name"]
            if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100 or any(ord(c) < 32 for c in name):
                raise ValueError("invalid playlist name")
            name = name.strip()
        if action in {"add", "remove"}:
            content_id = str(uuid.UUID(str(payload["contentId"])))
        if action == "add":
            session_id, owner = self._resolve_session(feed_session_token)
            if owner != account_id:
                raise InvalidFeedSession("feed session account mismatch")
        with self.connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        ("mobster:music-playlist:" + str(account_id),))
            cur.execute("SELECT name FROM music_playlist WHERE playlist_id = %s AND account_id = %s",
                        (playlist_id, account_id))
            existing = cur.fetchone()
            if action == "create":
                if existing:
                    return {"playlistId": playlist_id, "name": existing[0]}
                cur.execute("SELECT count(*) FROM music_playlist WHERE account_id = %s", (account_id,))
                if cur.fetchone()[0] >= 100:
                    raise ValueError("playlist limit reached")
                cur.execute("""INSERT INTO music_playlist (playlist_id, account_id, name)
                    VALUES (%s, %s, %s) ON CONFLICT (playlist_id) DO NOTHING""", (playlist_id, account_id, name))
                if not cur.rowcount:
                    raise ValueError("playlist identity conflict")
                return {"playlistId": playlist_id, "name": name}
            if not existing:
                raise PermissionError("playlist unavailable")
            if action == "rename":
                cur.execute("UPDATE music_playlist SET name = %s, updated_at = now() WHERE playlist_id = %s AND account_id = %s",
                            (name, playlist_id, account_id))
            elif action == "delete":
                cur.execute("DELETE FROM music_playlist WHERE playlist_id = %s AND account_id = %s", (playlist_id, account_id))
            elif action == "remove":
                cur.execute("DELETE FROM music_playlist_track WHERE playlist_id = %s AND content_id = %s",
                            (playlist_id, content_id))
            else:
                cur.execute("""SELECT 1 FROM feed_session_item e JOIN content_item c ON c.content_id = e.content_id
                    JOIN fluxhub_account a ON a.account_id = c.creator_account_id
                    WHERE e.feed_session_id = %s AND c.content_id = %s
                      AND c.media_type = 'audio' AND c.source_type = 'catalogue_asset' AND c.post_job IS NULL
                      AND c.visibility = 'public' AND c.publication_state = 'published'
                      AND c.rights_state = 'cleared' AND c.moderation_state = 'approved'
                      AND c.safety_state IN ('clean','unscanned') AND c.availability_state = 'available'
                      AND c.deleted_at IS NULL AND a.account_status = 'active'
                      AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id = %s AND b.blocked_account_id = c.creator_account_id)
                           OR (b.blocked_account_id = %s AND b.blocker_account_id = c.creator_account_id))""",
                    (session_id, content_id, account_id, account_id))
                if not cur.fetchone():
                    raise ValueError("track unavailable")
                cur.execute("SELECT count(*), COALESCE(bool_or(content_id = %s), false) FROM music_playlist_track WHERE playlist_id = %s",
                            (content_id, playlist_id))
                count, already_added = cur.fetchone()
                if count >= 500 and not already_added:
                    raise ValueError("playlist track limit reached")
                cur.execute("""INSERT INTO music_playlist_track (playlist_id, content_id)
                    VALUES (%s, %s) ON CONFLICT (playlist_id, content_id) DO NOTHING""", (playlist_id, content_id))
            if action in {"add", "remove"}:
                cur.execute("UPDATE music_playlist SET updated_at = now() WHERE playlist_id = %s AND account_id = %s",
                            (playlist_id, account_id))
        return {"playlistId": playlist_id, "ok": True}

    def get_music_library(self, kind, *, account_id, feed_session_token=None, limit=30, cursor=None, playlist_id=None):
        if not account_id:
            raise PermissionError("sign-in required")
        if kind not in {"recent", "saved", "liked", "playlist"} or not 1 <= limit <= 50:
            raise ValueError("invalid music collection or limit")
        if kind == "playlist":
            playlist_id = str(uuid.UUID(str(playlist_id)))
            with self.connection.cursor() as cur:
                cur.execute("SELECT 1 FROM music_playlist WHERE playlist_id = %s AND account_id = %s",
                            (playlist_id, account_id))
                if not cur.fetchone():
                    raise PermissionError("playlist unavailable")
        scope = "music_library_" + kind + (":" + playlist_id if kind == "playlist" else "")
        decoded = self._decode_cursor(cursor, scope, None, account_id)
        stamp = decoded["p"] if decoded else None
        identity = decoded["i"] if decoded else None
        if not feed_session_token:
            feed_session_token = self.issue_feed_session(account_id=account_id)["feedSessionToken"]
        session_id, owner = self._resolve_session(feed_session_token)
        if owner != account_id:
            raise InvalidFeedSession("feed session account mismatch")
        if kind == "recent":
            source = "music_recent_track l"
            when = "l.last_played_at"
            condition = "AND l.last_played_at >= now() - interval '90 days'"
            params = [account_id]
        elif kind == "playlist":
            source = "(SELECT t.content_id, t.added_at, p.account_id, p.playlist_id FROM music_playlist_track t JOIN music_playlist p ON p.playlist_id = t.playlist_id) l"
            when = "l.added_at"
            condition = "AND l.playlist_id = %s"
            params = [account_id, playlist_id]
        else:
            source = "feed_item_feedback l"
            when = "l.last_event_at"
            condition = "AND l.feedback_type = %s AND l.is_active"
            params = [account_id, "save" if kind == "saved" else "like"]
        # Identifiers above are fixed internal constants, never request strings.
        query = f"""SELECT c.content_id, c.title, a.username, {when}, c.creator_account_id, c.has_thumbnail
            FROM {source} JOIN content_item c ON c.content_id = l.content_id
            JOIN fluxhub_account a ON a.account_id = c.creator_account_id
            WHERE l.account_id = %s {condition}
              AND c.source_type = 'catalogue_asset' AND c.media_type = 'audio' AND c.post_job IS NULL
              AND c.visibility = 'public' AND c.publication_state = 'published'
              AND c.rights_state = 'cleared' AND c.moderation_state = 'approved'
              AND c.safety_state IN ('clean','unscanned') AND c.availability_state = 'available'
              AND c.deleted_at IS NULL AND a.account_status = 'active'
              AND NOT EXISTS (SELECT 1 FROM account_block b
                WHERE (b.blocker_account_id = %s AND b.blocked_account_id = c.creator_account_id)
                   OR (b.blocked_account_id = %s AND b.blocker_account_id = c.creator_account_id))
              AND (%s::timestamptz IS NULL OR ({when}, c.content_id) < (%s::timestamptz, %s::uuid))
            ORDER BY {when} DESC, c.content_id DESC LIMIT %s"""
        params.extend((account_id, account_id, stamp, stamp, identity, limit + 1))
        with self.connection.cursor() as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
            page = rows[:limit]
            # Register exposures for the existing scoped playback and feedback API.
            for row in page:
                cur.execute("""INSERT INTO feed_session_item (feed_session_id, content_id)
                    VALUES (%s, %s) ON CONFLICT (feed_session_id, content_id)
                    DO UPDATE SET last_served_at = now(), served_count = feed_session_item.served_count + 1""",
                    (session_id, row[0]))
        return {"items": [{"contentId": str(row[0]), "title": row[1], "creatorName": row[2],
                           "creatorId": str(row[4]), "mediaType": "audio", "sourceType": "catalogue_asset",
                           "hasThumbnail": bool(row[5])}
                          for row in page],
                "nextCursor": self._encode_cursor(scope, page[-1][3], page[-1][0], None, account_id)
                              if len(rows) > limit else None,
                "feedSessionToken": feed_session_token}

    def get_music_playback(self, token, content_id, account_id, delivery):
        session_id, owner = self._resolve_session(token)
        if owner != account_id:
            raise InvalidFeedSession('feed session account mismatch')
        with self.connection.cursor() as cur:
            cur.execute("""SELECT c.content_id FROM feed_session_item e
                JOIN content_item c ON c.content_id = e.content_id
                WHERE e.feed_session_id = %s AND c.content_id = %s
                  AND c.media_type = 'audio' AND c.source_type = 'catalogue_asset' AND c.post_job IS NULL
                  AND c.visibility = 'public'""", (session_id, content_id))
            if not cur.fetchone():
                return None
        if delivery is None:
            return None
        url = delivery.resolve_published_asset(self.connection, content_id,
            purpose='media', expires_in_seconds=300, account_id=account_id,
            feed_item={'contentId': content_id, 'sourceType': 'catalogue_asset', 'mediaType': 'audio'})
        return {'contentId': content_id, 'mediaUrl': url, 'expiresInSeconds': 300} if url else None

    def provider_ranking_profile(self, account_id):
        """Reuse trusted native interactions for signed-in provider discovery.

        External source pages are not native feed events. No guest session is
        minted, no provider history is written, and no profile is sent upstream.
        """
        if not account_id:
            return {}, {}
        profile, catalogue = self._ranking_profile([], account_id, None, "home")
        from .creator_suppression_service import get_suppressions
        profile["hidden_creators"] = get_suppressions(self.connection, account_id)["keys"]
        from .external_subscriptions import subscription_keys
        profile["external_subscription_keys"] = subscription_keys(self.connection, account_id)
        return profile, catalogue

    def _ranking_profile(self, candidates, account_id, session_id, surface):
        content_ids = [item["contentId"] for item in candidates]
        query, params = recent_ranking_events_query(account_id, session_id, surface)
        event_rows = []
        if query is not None:
            with self.connection.cursor() as cur:
                cur.execute(query, params)
                event_rows = cur.fetchall()
        event_payloads = []
        for row in event_rows:
            event_payloads.append({
                "eventId": row[0], "contentId": str(row[1]), "eventType": row[2],
                "occurredAt": row[3], "watchedDurationMs": row[4],
                "activeDurationMs": row[5], "position": row[6], "surface": row[7],
            })
        catalogue = {item["contentId"]: item for item in candidates}
        # Hydrate older interaction IDs from the canonical catalogue, not event payloads.
        old_ids = {str(e["contentId"]) for e in event_payloads} - set(content_ids)
        if old_ids:
            with self.connection.cursor() as cur:
                cur.execute(
                    """SELECT c.content_id, c.creator_account_id, a.username, c.title,
                              c.media_type, c.duration_ms,
                              COALESCE(array_agg(DISTINCT t.canonical_keyword)
                                       FILTER (WHERE t.topic_id IS NOT NULL), ARRAY[]::text[])
                       FROM content_item c
                       JOIN fluxhub_account a ON a.account_id = c.creator_account_id
                       LEFT JOIN content_item_topic cit ON cit.content_id = c.content_id
                       LEFT JOIN content_topic t ON t.topic_id = cit.topic_id
                       WHERE c.content_id = ANY(%s::uuid[])
                       GROUP BY c.content_id, a.username""",
                    (list(old_ids),),
                )
                for row in cur.fetchall():
                    catalogue[str(row[0])] = {
                        "contentId": str(row[0]), "creatorId": str(row[1]),
                        "creatorName": row[2], "title": row[3], "mediaType": row[4],
                        "durationMs": row[5], "topicNames": row[6] or [],
                    }
        followed_ids = []
        if account_id:
            with self.connection.cursor() as cur:
                cur.execute(
                    "SELECT followed_account_id FROM account_follow WHERE follower_account_id = %s",
                    (account_id,),
                )
                followed_ids = [str(row[0]) for row in cur.fetchall()]
        profile = {"events": event_payloads, "followed_creator_ids": followed_ids}
        return profile, catalogue

    def get_live_feed(self, feed_session_token=None, *, account_id=None, limit=20, cursor=None):
        """Native room metadata; never infer a live stream from an uploaded video."""
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        if cursor and not feed_session_token:
            raise InvalidFeedSession("live continuation requires the original feed session")
        if feed_session_token is None:
            feed_session_token = self.issue_feed_session(account_id=account_id)["feedSessionToken"]
        session_id, owner = self._resolve_session(feed_session_token)
        if owner != account_id:
            raise InvalidFeedSession("feed session account mismatch")
        from .feed_continuation import ranked_cursor_scope
        scope = ranked_cursor_scope("native-live-room-v1", session_id, owner, None)
        decoded = self._decode_cursor(cursor, scope, None, None)
        cursor_time = decoded["p"] if decoded else None
        cursor_id = decoded["i"] if decoded else None
        # A stable creation key, not a mutable heartbeat or rank, controls paging.
        # Recheck eligibility on every page. No exposure registration or playback
        # grants: this surface currently advertises rooms, not media assets.
        from .native_live_control import room_eligibility,camera_admissions
        with self.connection.cursor() as cur:
            activated=camera_admissions(cur)
            cur.execute(f"""SELECT r.room_id, c.content_id, c.creator_account_id, a.username,
                            c.title, r.scheduled_start, r.scheduled_end,
                            CASE WHEN r.room_state = 'broadcasting' THEN 'live' ELSE 'upcoming' END,
                            r.created_at, c.language, c.content_quality_score,
                            ARRAY(SELECT DISTINCT t.canonical_keyword
                                  FROM content_item_topic cit JOIN content_topic t ON t.topic_id=cit.topic_id
                                  WHERE cit.content_id=c.content_id ORDER BY t.canonical_keyword LIMIT 24)
                       FROM native_live_room r
                       JOIN content_item c ON c.content_id = r.content_id
                       JOIN fluxhub_account a ON a.account_id = c.creator_account_id
                       WHERE {room_eligibility(viewer=owner, viewer_scoped=True,activation=activated)}
                         AND r.scheduled_end > now()
                         AND (
                           (r.room_state = 'scheduled' AND r.scheduled_start > now()
                               AND r.scheduled_start <= now() + interval '7 days')
                           OR (r.room_state = 'broadcasting' AND r.started_at <= now()
                               AND r.heartbeat_at BETWEEN now() - interval '90 seconds' AND now())
                         )
                         AND (%s::timestamptz IS NULL OR (r.created_at, r.room_id) < (%s::timestamptz, %s::uuid))
                         AND (%s::uuid IS NULL OR NOT EXISTS (
                           SELECT 1 FROM account_block b
                           WHERE (b.blocker_account_id = %s::uuid AND b.blocked_account_id = c.creator_account_id)
                              OR (b.blocker_account_id = c.creator_account_id AND b.blocked_account_id = %s::uuid)))
                         AND (%s::uuid IS NULL OR NOT EXISTS (
                           SELECT 1 FROM mobster_creator_suppression s
                           WHERE s.account_id = %s::uuid AND s.creator_key IN (
                             'mobster:@id:' || encode(convert_to(c.creator_account_id::text, 'UTF8'), 'hex'),
                             'mobster:' || lower(btrim(a.username)))))
                         AND (%s::uuid IS NULL OR NOT EXISTS (
                           SELECT 1 FROM feed_item_feedback f
                           WHERE f.account_id = %s::uuid AND f.content_id = c.content_id
                             AND f.is_active = TRUE AND f.feedback_type IN ('dislike','not_interested')))
                       ORDER BY r.created_at DESC, r.room_id DESC LIMIT %s""",
                        (cursor_time, cursor_time, cursor_id, owner, owner, owner, owner, owner, owner, owner, limit + 1))
            rows = cur.fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        from .native_live_grants import viewer_access_enabled
        items = [{
            "feedItemId": str(row[0]), "roomId": str(row[0]), "contentId": str(row[1]),
            "creatorId": str(row[2]), "creatorName": row[3], "title": row[4],
            "sourceType": "native_live_room", "mediaType": "video",
            "scheduledStart": _iso(row[5]), "scheduledEnd": _iso(row[6]), "liveState": row[7],
            "statusSource": "trusted_room_state", "playbackPolicy": "unavailable",
            # Capability hint only: no URL or grant, no claim of media-host health.
            "viewerAccess": row[7] == "live" and viewer_access_enabled(str(row[0]),activation=activated,slot_verified=True),
            "mediaUrl": None, "thumbnailUrl": None,
        } for row in rows]
        # Freeze the continuation boundary BEFORE ranking. A changing interest
        # profile cannot move the keyset boundary or cause ranked-page repeats.
        next_cursor = self._encode_cursor(scope, rows[-1][8], rows[-1][0], None, None) if has_more else None
        if items:
            candidates = [{
                "contentId": item["contentId"], "creatorId": item["creatorId"],
                "creatorName": item["creatorName"], "title": item["title"] or "Untitled room",
                "mediaType": "video", "publishedAt": row[8], "language": row[9],
                "contentQualityScore": row[10], "topicNames": list(row[11] or []),
                # Never use VOD view count, duration or playability as live evidence.
            } for item, row in zip(items, rows)]
            profile, catalogue = self._ranking_profile(candidates, owner, session_id, "live")
            ordered = ranking_service.rank_live_candidates(candidates, profile, interaction_catalogue=catalogue)
            by_id = {item["contentId"]: item for item in items}
            items = [by_id[record["contentId"]] for record in ordered]
        return {"surface": "live", "items": items, "hasMore": has_more,
                "nextCursor": next_cursor, "feedSessionToken": feed_session_token}

    def get_ranked_feed(self, feed_session_token=None, *, account_id=_UNSET,
                        surface="home", limit=20, cursor=None,
                        topic_id=None, creator_id=None, music_query=None, preferred_languages=None):
        if music_query is not None:
            if surface != "music" or not isinstance(music_query, str):
                raise ValueError("search is only available for music")
            music_query = " ".join(music_query.split()).lower()
            if not 2 <= len(music_query) <= 100:
                raise ValueError("music query must be 2 to 100 characters")
        if surface not in {"home", "shorts", "topic", "creator", "music"}:
            raise ValueError("unsupported feed surface")
        limit = min(50, max(1, int(limit)))
        expected_account_id = account_id
        if account_id is _UNSET:
            account_id = None
        if feed_session_token is None:
            issued = self.issue_feed_session(account_id=account_id)
            feed_session_token = issued["feedSessionToken"]
        session_id, session_account_id = self._resolve_session(feed_session_token)
        if expected_account_id is not _UNSET and session_account_id != expected_account_id:
            raise InvalidFeedSession("feed session account mismatch")
        account_id = session_account_id
        from .feed_continuation import ranked_cursor_scope
        cursor_scope = ranked_cursor_scope(surface, session_id, account_id, music_query)
        if music_query:
            # Chronological search cursors are not compatible with relevance keysets.
            cursor_scope = "music-relevance-v1:" + cursor_scope
        decoded = self._decode_cursor(cursor, cursor_scope, topic_id, creator_id)
        cursor_tier = decoded.get("r") if decoded else None
        if music_query and decoded and cursor_tier is None:
            raise InvalidFeedCursor("missing search relevance boundary")
        cursor_time = decoded["p"] if decoded else None
        cursor_id = decoded["i"] if decoded else None
        pending = decoded.get("pending", []) if decoded else []
        injected = decoded.get("injected", []) if decoded else []
        hybrid_enabled = (not decoded and surface in {"home", "shorts", "music"}
                          and not music_query and not creator_id
                          and os.environ.get("MOBSTER_HYBRID_RECALL_ENABLED", "").lower() == "true")
        # New requests rank a bounded lookahead window. Continuations revisit
        # only signed pending IDs and recheck all current eligibility filters.
        window_limit = min(80, limit * 3) if surface in {"home", "shorts", "music"} else limit
        if hybrid_enabled:
            window_limit = min(window_limit, 68)
        if surface == "topic" and not topic_id:
            raise ValueError("topic_id is required for topic feed")
        if surface != "topic" and topic_id:
            raise ValueError("topic_id is only valid for topic feed")
        if surface == "creator" and not creator_id:
            raise ValueError("creator_id is required for creator feed")
        if surface not in {"creator", "music"} and creator_id:
            raise ValueError("creator_id is only valid for creator or music feed")

        query = """SELECT c.content_id, c.creator_account_id, a.username,
                          c.source_type, c.media_type, c.mime_type, c.title,
                          c.body_text, c.language, c.duration_ms, c.has_thumbnail,
                          c.view_count, c.content_quality_score, c.playability_score,
                          c.is_short, c.published_at,
                          COALESCE(array_agg(DISTINCT t.canonical_keyword)
                                   FILTER (WHERE t.topic_id IS NOT NULL), ARRAY[]::text[]) AS topics,
                          COALESCE(array_agg(DISTINCT cit.topic_id)
                                   FILTER (WHERE cit.topic_id IS NOT NULL), ARRAY[]::uuid[]) AS topic_ids,
                          sp.attachment_content_id
                   FROM content_item c
                   JOIN fluxhub_account a ON a.account_id = c.creator_account_id
                   LEFT JOIN content_item_topic cit ON cit.content_id = c.content_id
                   LEFT JOIN content_topic t ON t.topic_id = cit.topic_id
                   LEFT JOIN social_post sp ON sp.post_id = c.content_id
                   WHERE c.post_job IS NULL
                     AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
                     AND (
                         c.visibility = 'public'
                         OR (
                           c.source_type = 'social_post'
                           AND c.visibility = 'unlisted'
                           AND sp.visibility = 'followers'
                           AND %s::uuid IS NOT NULL
                           AND EXISTS (
                             SELECT 1 FROM account_follow audience
                             WHERE audience.follower_account_id = %s
                               AND audience.followed_account_id = c.creator_account_id
                           )
                         )
                     )
                     AND (c.source_type <> 'social_post'
                          OR (sp.post_id IS NOT NULL
                              AND sp.visibility IN ('public','followers')
                              AND sp.publication_state = 'published'))
                     AND c.publication_state = 'published'
                     AND (
                       c.rights_state = 'cleared'
                       OR (c.source_type = 'social_post' AND c.rights_state = 'pending')
                     )
                     AND c.moderation_state = 'approved'
                     AND c.safety_state IN ('clean','unscanned')
                     AND c.availability_state = 'available'
                     AND c.deleted_at IS NULL
                     AND a.account_status = 'active'
                     AND ((%s::uuid[] IS NOT NULL AND c.content_id = ANY(%s::uuid[]))
                          OR (%s::uuid[] IS NULL AND (%s::timestamptz IS NULL OR c.published_at < %s
                          OR (c.published_at = %s AND c.content_id < %s::uuid))))
                     AND (%s <> 'shorts' OR (c.media_type = 'video' AND c.is_short))
                     AND (%s <> 'music' OR (c.media_type = 'audio' AND c.source_type = 'catalogue_asset' AND c.visibility = 'public' AND c.rights_state = 'cleared'))
                     AND (%s::text IS NULL OR
                          to_tsvector('simple', c.title) @@ plainto_tsquery('simple', %s)
                          OR strpos(lower(a.username), %s) > 0
                          OR strpos(lower(c.title), %s) = 1
                          OR EXISTS (
                              SELECT 1 FROM content_item_topic search_topic
                              JOIN content_topic label ON label.topic_id=search_topic.topic_id
                              WHERE search_topic.content_id=c.content_id
                                AND to_tsvector('simple',label.canonical_keyword) @@ plainto_tsquery('simple',%s)))
                     AND (%s::uuid IS NULL OR c.creator_account_id = %s::uuid)
                     AND (%s <> 'topic' OR EXISTS (
                         SELECT 1 FROM content_item_topic filter_topic
                         WHERE filter_topic.content_id = c.content_id
                           AND filter_topic.topic_id = %s::uuid))
                     AND (%s::uuid IS NULL OR NOT EXISTS (
                         SELECT 1 FROM account_block b
                         WHERE (b.blocker_account_id = %s::uuid
                                AND b.blocked_account_id = c.creator_account_id)
                            OR (b.blocker_account_id = c.creator_account_id
                                AND b.blocked_account_id = %s::uuid)))
                     AND (%s::uuid IS NULL OR NOT EXISTS (
                         SELECT 1 FROM feed_item_feedback f
                         WHERE f.account_id = %s::uuid AND f.content_id = c.content_id
                           AND f.is_active = TRUE AND f.feedback_type IN ('dislike','not_interested')))
                   GROUP BY c.content_id, a.username, sp.attachment_content_id
                   ORDER BY c.published_at DESC, c.content_id DESC
                   LIMIT %s"""
        params = (
            account_id, account_id,
            pending or None, pending or None, pending or None,
            cursor_time, cursor_time, cursor_time, cursor_id,
            surface, surface, music_query, music_query, music_query, music_query, music_query, creator_id, creator_id,
            surface, topic_id,
            account_id, account_id, account_id,
            account_id, account_id, (len(pending) if pending else window_limit + 1),
        )
        if music_query:
            # Use the same eligible catalogue query; the only difference is
            # the relevance keyset. No new endpoint, ledger or provider lane.
            query, params = music_search_relevance_query(query, params, music_query,
                cursor_tier, cursor_time, cursor_id)
        if surface in ("home", "shorts"):
            from .community_service import native_catalogue_filter
            query = query.replace("GROUP BY c.content_id, a.username, sp.attachment_content_id",
                native_catalogue_filter + " GROUP BY c.content_id, a.username, sp.attachment_content_id")
        if account_id and surface in {"home", "shorts", "topic", "music"} and not music_query and not creator_id:
            # Apply before LIMIT, including signed pending windows and hybrid recall.
            # An explicit creator page or search is not a recommendation.
            query = query.replace("GROUP BY c.content_id, a.username, sp.attachment_content_id",
                """AND NOT EXISTS (
                    SELECT 1 FROM mobster_creator_suppression s
                    WHERE s.account_id = %s::uuid AND s.creator_key IN (
                        'mobster:@id:' || encode(convert_to(c.creator_account_id::text, 'UTF8'), 'hex'),
                        'mobster:' || lower(btrim(a.username))))
                   GROUP BY c.content_id, a.username, sp.attachment_content_id""")
            params = (*params[:-1], account_id, params[-1])
        if injected:
            if pending:
                from .recommendation import vector_index
                # Supplement candidates retain the stricter public eligibility
                # requirement even if their publication settings change.
                extra_condition = "AND (NOT (c.content_id = ANY(%s::uuid[])) OR (" + vector_index._PUBLIC + "))"
            else:
                extra_condition = "AND NOT (c.content_id = ANY(%s::uuid[]))"
            query = query.replace("GROUP BY c.content_id, a.username, sp.attachment_content_id",
                extra_condition + "\n                   GROUP BY c.content_id, a.username, sp.attachment_content_id")
            params = (*params[:-1], injected, params[-1])
        with self.connection.cursor() as cur:
            cur.execute(bounded_candidate_topics_query(query, music_search=bool(music_query)), params)
            rows = cur.fetchall()
        has_more = bool(decoded.get("o")) if pending else len(rows) > window_limit
        rows = rows if pending else rows[:window_limit]
        if not rows and pending and has_more:
            # All pending items became ineligible. Continue beyond the original
            # window boundary rather than terminating a nonempty older feed.
            next_cursor = self._encode_cursor(cursor_scope, cursor_time, cursor_id, topic_id, creator_id,
                injected=injected, relevance_tier=cursor_tier)
            return self.get_ranked_feed(feed_session_token, account_id=account_id,
                surface=surface, limit=limit, cursor=next_cursor, topic_id=topic_id,
                creator_id=creator_id, music_query=music_query, preferred_languages=preferred_languages)
        if not rows:
            return {"items": [], "nextCursor": None, "hasMore": False,
                    "feedSessionToken": feed_session_token}

        def candidate_record(row):
            content_id = str(row[0])
            return {
                "contentId": content_id, "creatorId": str(row[1]),
                "creatorName": row[2], "sourceType": row[3], "mediaType": row[4],
                "mediaMimeType": row[5], "title": row[6], "bodyText": row[7],
                "language": row[8], "durationMs": row[9], "hasThumbnail": row[10],
                "viewCount": row[11], "contentQualityScore": row[12],
                "playabilityScore": row[13], "isShort": row[14],
                "publishedAt": row[15], "topicNames": row[16],
                "topicIds": [str(topic_id) for topic_id in (row[17] or [])],
                "attachmentContentId": str(row[18]) if row[18] else None,
                **({"searchTier": row[19]} if music_query else {}),
            }
        candidates = [candidate_record(row) for row in rows]
        profile, catalogue = self._ranking_profile(candidates, account_id, session_id, surface)
        if preferred_languages and not music_query:
            profile["preferred_languages"]=list(preferred_languages)[:3]
        if hybrid_enabled:
            # Optional recall must not poison the baseline transaction if the
            # rehearsal schema or a retriever is unavailable.
            from .recommendation import hybrid_recall, vector_index
            with self.connection.cursor() as cur:
                cur.execute("SAVEPOINT mobster_hybrid_recall")
                try:
                    extra_ids = hybrid_recall.recall(self.connection, profile, catalogue,
                        surface=surface, account_id=account_id,
                        excluded={item["contentId"] for item in candidates},
                        use_ann=os.environ.get("MOBSTER_ANN_ENABLED", "").lower() == "true")
                    if extra_ids:
                        strict_query = query.replace(
                            "GROUP BY c.content_id, a.username, sp.attachment_content_id",
                            "AND " + vector_index._PUBLIC + "\n                   GROUP BY c.content_id, a.username, sp.attachment_content_id")
                        extra_params = (*params[:2], extra_ids, extra_ids, extra_ids,
                                        *params[5:-1], len(extra_ids))
                        cur.execute(bounded_candidate_topics_query(strict_query), extra_params)
                        extra_rows = cur.fetchall()
                        extras = [candidate_record(row) for row in extra_rows]
                        # Ledger applies only when moving past the current window.
                        # Pending IDs are still rehydrated and ranked normally.
                        injected = [item["contentId"] for item in extras]
                        candidates.extend(extras)
                        catalogue.update({item["contentId"]: item for item in extras})
                except Exception as error:
                    cur.execute("ROLLBACK TO SAVEPOINT mobster_hybrid_recall")
                    logging.getLogger(__name__).warning("Optional hybrid recall failed: %s", type(error).__name__)
                finally:
                    cur.execute("RELEASE SAVEPOINT mobster_hybrid_recall")
        if music_query:
            # Explicit search must not consume generic discovery exploration slots.
            profile["active_query"] = music_query
        ranked = ranking_service.rank_feed_candidates(
            candidates, profile, surface=surface, eligibility_filtered=True,
            interaction_catalogue=catalogue,
        )
        # Freeze the original chronological boundary while draining the ranked
        # window. Re-ranking pending rows cannot skip or duplicate already served IDs.
        boundary_time, boundary_id = (cursor_time, cursor_id) if pending else (rows[-1][15], rows[-1][0])
        boundary_tier = (cursor_tier if pending else rows[-1][19]) if music_query else None
        remaining = [item["contentId"] for item in ranked[limit:]]
        ranked = ranked[:limit]
        # Record server-served candidates so client events cannot invent impressions
        # or submit engagement for arbitrary catalogue IDs.
        # A single bounded upsert avoids one database round trip per result.
        # Sorting IDs gives concurrent workers a consistent lock acquisition order.
        served_ids = sorted({item["contentId"] for item in ranked})
        if served_ids:
            with self.connection.cursor() as cur:
                cur.execute(
                    """INSERT INTO feed_session_item
                       (feed_session_id, content_id, first_served_at, last_served_at, served_count)
                       SELECT %s, ids.content_id, now(), now(), 1
                       FROM unnest(%s::uuid[]) AS ids(content_id)
                       ORDER BY ids.content_id
                       ON CONFLICT (feed_session_id, content_id)
                       DO UPDATE SET last_served_at = now(),
                                     served_count = feed_session_item.served_count + 1""",
                    (session_id, served_ids),
                )
        next_cursor = None
        if remaining or has_more:
            next_cursor = self._encode_cursor(cursor_scope, boundary_time, boundary_id,
                topic_id, creator_id, pending=remaining, older=has_more, injected=injected,
                relevance_tier=boundary_tier)
        feed_items = []
        for item in ranked:
            content_id = item["contentId"]
            media_type = item["mediaType"]
            source_type = item["sourceType"]
            feed_items.append({
                "feedItemId": content_id,
                "contentId": content_id,
                "postId": content_id if source_type == "social_post" else None,
                "creatorId": item["creatorId"],
                "creatorName": item.get("creatorName") or "",
                "sourceType": source_type,
                "mediaType": media_type,
                "title": item.get("title") or "",
                "body": item.get("bodyText") or "",
                "attachmentContentId": item.get("attachmentContentId"),
                "mediaMimeType": item.get("mediaMimeType"),
                "durationMs": item.get("durationMs"),
                "hasThumbnail": bool(item.get("hasThumbnail")),
                "isShort": bool(item.get("isShort")),
                "viewCount": int(item.get("viewCount") or 0),
                "topicNames": item.get("topicNames") or [],
                "topicIds": item.get("topicIds") or [],
                "language": item.get("language"),
                "publishedAt": _iso(item["publishedAt"]) if item.get("publishedAt") is not None else None,
                "rankingContext": ranking_service.ranking_context(surface),
            })
        return {"items": feed_items, "nextCursor": next_cursor, "hasMore": next_cursor is not None,
                "feedSessionToken": feed_session_token}



def music_search_relevance_query(query, params, term, tier, published, content_id):
    """Extend the existing catalogue query with a server-authoritative search tier.

    Placeholder ordering is deliberately isolated here: prepend the search
    term, replace the four chronological boundary parameters and remove the
    five legacy search-admission parameters. The eligibility gates stay intact.
    """
    replacements = (
        ("sp.attachment_content_id\n                   FROM content_item c",
         "sp.attachment_content_id, search_rank.tier\n                   FROM content_item c"),
        ("LEFT JOIN social_post sp ON sp.post_id = c.content_id\n                   WHERE",
         """LEFT JOIN social_post sp ON sp.post_id = c.content_id
                   CROSS JOIN (SELECT %s::text AS term) search
                   CROSS JOIN LATERAL (
                       SELECT mobster_music_search_tier(c.title,a.username,search.term,
                           EXISTS (
                               SELECT 1 FROM content_item_topic search_topic
                               JOIN content_topic label ON label.topic_id=search_topic.topic_id
                               WHERE search_topic.content_id=c.content_id
                               AND to_tsvector('simple',label.canonical_keyword)
                                   @@ plainto_tsquery('simple',search.term)
                           )) AS tier
                   ) search_rank
                   WHERE"""),
        ("(%s::timestamptz IS NULL OR c.published_at < %s\n                          OR (c.published_at = %s AND c.content_id < %s::uuid))",
         "(%s::int IS NULL OR (search_rank.tier,c.published_at,c.content_id) < (%s::int,%s::timestamptz,%s::uuid))"),
        ("AND (%s::text IS NULL OR\n                          to_tsvector('simple', c.title) @@ plainto_tsquery('simple', %s)\n                          OR strpos(lower(a.username), %s) > 0\n                          OR strpos(lower(c.title), %s) = 1\n                          OR EXISTS (\n                              SELECT 1 FROM content_item_topic search_topic\n                              JOIN content_topic label ON label.topic_id=search_topic.topic_id\n                              WHERE search_topic.content_id=c.content_id\n                                AND to_tsvector('simple',label.canonical_keyword) @@ plainto_tsquery('simple',%s)))", "AND search_rank.tier > 0"),
        ("GROUP BY c.content_id, a.username, sp.attachment_content_id",
         "GROUP BY c.content_id, a.username, sp.attachment_content_id, search_rank.tier"),
        ("ORDER BY c.published_at DESC, c.content_id DESC",
         "ORDER BY search_rank.tier DESC, c.published_at DESC, c.content_id DESC"),
    )
    for old,new in replacements:
        if query.count(old)!=1:
            raise RuntimeError("native music search query contract changed")
        query=query.replace(old,new)
    result=(term,*params[:5],tier,tier,published,content_id,*params[9:11],*params[16:])
    if query.count("%s")!=len(result):
        raise RuntimeError("native music search parameter mismatch")
    return query,result
