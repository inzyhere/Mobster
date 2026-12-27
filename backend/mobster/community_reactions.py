"""Public community post likes, sharing existing discovery feedback state."""
from __future__ import annotations
import uuid
from .notification_service import emit_post_like


def public_post_like_count_sql(target):
    return """(SELECT count(*) FROM feed_item_feedback f
        JOIN fluxhub_account a ON a.account_id=f.account_id AND a.account_status='active'
        WHERE f.content_id=""" + target + """ AND f.feedback_type='like' AND f.is_active
          AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
            (b.blocker_account_id=%s AND b.blocked_account_id=f.account_id)
            OR (b.blocked_account_id=%s AND b.blocker_account_id=f.account_id)))"""


def public_post_like_count(cur, owner, post):
    cur.execute("SELECT " + public_post_like_count_sql("%s"), (post, owner, owner))
    return int(cur.fetchone()[0])


def set_post_like(connection, account_id, payload):
    from .comment_service import _eligible
    if not isinstance(payload, dict) or set(payload) not in (
            {"postId", "liked"}, {"postId", "reaction"}, {"postId", "notInterested"}):
        raise ValueError("invalid reaction")
    owner = str(uuid.UUID(str(account_id)))
    post = str(uuid.UUID(str(payload["postId"])))
    legacy = "liked" in payload
    preference = "notInterested" in payload
    if legacy or preference:
        active = payload["liked" if legacy else "notInterested"]
        if type(active) is not bool:
            raise ValueError("boolean required")
        kind = "like" if legacy else "not_interested"
    else:
        kind = payload["reaction"]
        if kind not in ("like", "dislike", "none"):
            raise ValueError("invalid reaction")
        active = kind != "none"
        if not active:
            kind = "like"
    with connection.cursor() as cur:
        author = _eligible(cur, owner, post)
        cur.execute("""WITH locked AS (SELECT pg_advisory_xact_lock(hashtextextended(%s,0)))
                       INSERT INTO feed_item_feedback
                       (account_id, content_id, feedback_type, is_active, last_event_at)
                       SELECT %s, %s, %s, %s, clock_timestamp() FROM locked
                       ON CONFLICT (account_id, content_id, feedback_type) DO UPDATE
                       SET is_active = EXCLUDED.is_active,
                           last_event_at = GREATEST(feed_item_feedback.last_event_at, EXCLUDED.last_event_at),
                           updated_at = now()
                       WHERE feed_item_feedback.is_active IS DISTINCT FROM EXCLUDED.is_active
                       RETURNING is_active""", (owner + post, owner, post, kind, active))
        changed = cur.fetchone() is not None
        if not preference and (not legacy or active):
            cur.execute("""UPDATE feed_item_feedback SET is_active=false, updated_at=now(),
                           last_event_at=clock_timestamp() WHERE account_id=%s AND content_id=%s
                           AND feedback_type=%s AND is_active""",
                        (owner, post, "dislike" if kind == "like" else "like"))
        count = public_post_like_count(cur, owner, post)
    liked = active and kind == "like"
    if liked and changed and author is not None and author != owner:
        emit_post_like(connection, author, owner, post)
    if preference:
        return {"postId": post, "notInterested": active}
    return {"postId": post, "liked": liked, "likeCount": count,
            **({} if legacy else {"disliked": active and kind == "dislike"})}
