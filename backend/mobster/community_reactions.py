"""Public community post likes, sharing existing discovery feedback state."""
from __future__ import annotations
import uuid
from .notification_service import emit_post_like


def set_post_like(connection, account_id, payload):
    if not isinstance(payload, dict) or set(payload) != {"postId", "liked"}:
        raise ValueError("postId and liked required")
    if type(payload["liked"]) is not bool:
        raise ValueError("liked must be a boolean")
    try:
        owner = str(uuid.UUID(str(account_id)))
        post = str(uuid.UUID(str(payload["postId"])))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid account or post ID") from None
    liked = payload["liked"]
    with connection.cursor() as cur:
        cur.execute("""SELECT sp.creator_account_id FROM social_post sp
                       JOIN content_item ci ON ci.content_id = sp.post_id
                       JOIN fluxhub_account a ON a.account_id = sp.creator_account_id
                       WHERE sp.post_id = %s AND sp.post_type IN ('text','image','video','audio')
                         AND (sp.post_type = 'text' OR (ci.rights_state = 'cleared' AND EXISTS (
                             SELECT 1 FROM content_item asset WHERE asset.content_id = sp.attachment_content_id
                               AND asset.creator_account_id = sp.creator_account_id
                               AND asset.media_type = sp.post_type
                               AND asset.source_type = 'catalogue_asset'
                               AND asset.visibility = 'public' AND asset.publication_state = 'published'
                               AND asset.rights_state = 'cleared' AND asset.moderation_state = 'approved'
                               AND asset.safety_state IN ('clean','unscanned') AND asset.availability_state = 'available'
                               AND asset.deleted_at IS NULL)))
                         AND sp.publication_state = 'published' AND sp.visibility = 'public'
                         AND ci.publication_state = 'published' AND ci.visibility = 'public'
                         AND ci.moderation_state = 'approved'
                         AND ci.rights_state IN ('pending','cleared')
                         AND ci.safety_state IN ('clean','unscanned') AND ci.availability_state = 'available'
                         AND ci.deleted_at IS NULL AND a.account_status = 'active'
                         AND NOT EXISTS (SELECT 1 FROM account_block b
                             WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                                OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))
                       FOR SHARE OF sp, ci, a""", (post, owner, owner))
        row = cur.fetchone()
        if not row:
            raise ValueError("post unavailable")
        author = str(row[0])
        cur.execute("""INSERT INTO feed_item_feedback
                       (account_id, content_id, feedback_type, is_active, last_event_at)
                       VALUES (%s, %s, 'like', %s, clock_timestamp())
                       ON CONFLICT (account_id, content_id, feedback_type) DO UPDATE
                       SET is_active = EXCLUDED.is_active,
                           last_event_at = GREATEST(feed_item_feedback.last_event_at, EXCLUDED.last_event_at),
                           updated_at = now()
                       WHERE feed_item_feedback.is_active IS DISTINCT FROM EXCLUDED.is_active
                       RETURNING is_active""", (owner, post, liked))
        changed = cur.fetchone() is not None
        cur.execute("""SELECT count(*) FROM feed_item_feedback
                       WHERE content_id = %s AND feedback_type = 'like' AND is_active""", (post,))
        count = int(cur.fetchone()[0])
    if liked and changed and author != owner:
        emit_post_like(connection, author, owner, post)
    return {"postId": post, "liked": liked, "likeCount": count}
