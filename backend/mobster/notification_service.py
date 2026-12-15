"""Account-owned native activity inbox. No client-supplied notification creation."""
from __future__ import annotations
import uuid
from datetime import datetime


def _id(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("invalid account or notification ID") from None


def emit_new_follower(connection, recipient, actor):
    """Trusted producer, called only after a real new follow in its transaction."""
    recipient, actor = _id(recipient), _id(actor)
    if recipient == actor:
        raise ValueError("cannot follow yourself")
    with connection.cursor() as cur:
        # One event per actor/recipient prevents repeated follow/unfollow spam.
        cur.execute("""INSERT INTO mobster_notification
            (notification_id, recipient_id, actor_id, kind)
            VALUES (%s, %s, %s, 'new_follower')
            ON CONFLICT DO NOTHING""",
            (str(uuid.uuid4()), recipient, actor))


def emit_post_like(connection, recipient, actor, post):
    recipient, actor, post = _id(recipient), _id(actor), _id(post)
    if recipient == actor:
        return
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_notification
            (notification_id, recipient_id, actor_id, kind, post_id)
            VALUES (%s, %s, %s, 'post_like', %s)
            ON CONFLICT DO NOTHING""",
            (str(uuid.uuid4()), recipient, actor, post))


def emit_post_comment(connection, recipient, actor, post):
    recipient, actor, post = _id(recipient), _id(actor), _id(post)
    if recipient == actor:
        return
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_notification
            (notification_id, recipient_id, actor_id, kind, post_id)
            VALUES (%s, %s, %s, 'post_comment', %s) ON CONFLICT DO NOTHING""",
            (str(uuid.uuid4()), recipient, actor, post))


_VISIBLE_INBOX = """FROM mobster_notification n JOIN fluxhub_account a ON a.account_id = n.actor_id
                  WHERE n.recipient_id = %s AND n.dismissed_at IS NULL
                    AND n.kind IN ('new_follower','post_like','post_comment','comment_reply','comment_like','creator_publication','creator_live')
                    AND a.account_status = 'active'
                    AND ((n.kind = 'new_follower' AND EXISTS (
                        SELECT 1 FROM account_follow f
                        WHERE f.follower_account_id = n.actor_id AND f.followed_account_id = n.recipient_id
                    )) OR (n.kind='creator_live' AND mobster_live_notice_visible(n.room_id,n.recipient_id,n.actor_id)) OR (n.kind='creator_publication' AND mobster_publication_notice_visible(n.post_id,n.recipient_id,n.actor_id)) OR (n.kind='comment_like' AND mobster_comment_like_visible(n.comment_id,n.recipient_id,n.actor_id)) OR EXISTS (
                        SELECT 1 FROM social_post sp
                        JOIN content_item ci ON ci.content_id = sp.post_id
                         WHERE sp.post_id = n.post_id
                          AND (n.kind = 'comment_reply' OR sp.creator_account_id = n.recipient_id)
                          AND sp.visibility = 'public' AND sp.publication_state = 'published'
                          AND ci.visibility = 'public' AND ci.publication_state = 'published'
                          AND ci.moderation_state = 'approved' AND ci.deleted_at IS NULL
                          AND ci.rights_state IN ('pending','cleared')
                          AND ci.safety_state = 'clean' AND ci.availability_state = 'available'
                          AND ((n.kind = 'post_like' AND EXISTS (
                              SELECT 1 FROM feed_item_feedback f WHERE f.content_id = sp.post_id
                                AND f.account_id = n.actor_id AND f.feedback_type = 'like' AND f.is_active))
                            OR (n.kind = 'post_comment' AND EXISTS (
                              SELECT 1 FROM mobster_post_comment c WHERE c.post_id = sp.post_id
                                AND c.author_id = n.actor_id AND c.state = 'approved'))
                            OR (n.kind = 'comment_reply' AND EXISTS (
                              SELECT 1 FROM mobster_post_comment c
                              JOIN mobster_post_comment p ON p.comment_id=c.parent_id AND p.post_id=c.post_id
                              WHERE c.post_id=sp.post_id AND c.author_id=n.actor_id AND c.state='approved'
                                AND p.author_id=n.recipient_id AND p.state='approved' AND p.parent_id IS NULL
                                AND NOT EXISTS (SELECT 1 FROM account_block b
                                  WHERE (b.blocker_account_id=n.recipient_id AND b.blocked_account_id=sp.creator_account_id)
                                     OR (b.blocked_account_id=n.recipient_id AND b.blocker_account_id=sp.creator_account_id))
                                AND EXISTS (SELECT 1 FROM fluxhub_account creator
                                    WHERE creator.account_id=sp.creator_account_id AND creator.account_status='active')
                                AND (sp.post_type='text' OR (ci.rights_state='cleared' AND EXISTS (
                                    SELECT 1 FROM content_item asset WHERE asset.content_id=sp.attachment_content_id
                                      AND asset.creator_account_id=sp.creator_account_id AND asset.media_type=sp.post_type
                                      AND asset.source_type='catalogue_asset' AND asset.visibility='public'
                                      AND asset.publication_state='published' AND asset.moderation_state='approved'
                                      AND asset.rights_state='cleared' AND asset.safety_state IN ('clean','unscanned')
                                      AND asset.availability_state='available' AND asset.deleted_at IS NULL))))))))
                    AND NOT EXISTS (SELECT 1 FROM account_block b
                       WHERE (b.blocker_account_id = n.recipient_id AND b.blocked_account_id = n.actor_id)
                          OR (b.blocked_account_id = n.recipient_id AND b.blocker_account_id = n.actor_id))"""


def unread_count(connection, account_id):
    owner = _id(account_id)
    with connection.cursor() as cur:
        # Use the same visibility predicate as inbox; cap display at 99+.
        cur.execute("SELECT count(*) FROM (SELECT 1 " + _VISIBLE_INBOX +
                    " AND n.read_at IS NULL LIMIT 100) AS unread", (owner,))
        return {"unreadCount": int(cur.fetchone()[0])}


def inbox(connection, account_id, *, limit=20, cursor=None):
    owner = _id(account_id)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    params = [owner]
    boundary = ""
    if cursor is not None:
        try:
            raw_stamp, raw_id = cursor.split("|", 1)
            stamp = datetime.fromisoformat(raw_stamp)
            if stamp.tzinfo is None:
                raise ValueError("invalid cursor")
            boundary = " AND (n.created_at, n.notification_id) < (%s, %s)"
            params.extend([stamp, _id(raw_id)])
        except (ValueError, AttributeError, TypeError, OverflowError):
            raise ValueError("invalid inbox cursor") from None
    params.append(limit + 1)
    with connection.cursor() as cur:
        cur.execute("""SELECT n.notification_id, n.actor_id, a.display_name,
                       a.username, n.kind, n.created_at, n.read_at, n.post_id
                  """ + _VISIBLE_INBOX
                    + boundary + " ORDER BY n.created_at DESC, n.notification_id DESC LIMIT %s", params)
        rows = cur.fetchall()
    items = [{"id": str(r[0]), "actorId": str(r[1]),
              "actorName": r[2] or ("Mobster member" if r[3].startswith("m_") else r[3]),
              "kind": r[4], "createdAt": r[5].isoformat(),
              "read": r[6] is not None, "postId": str(r[7]) if r[7] else None} for r in rows[:limit]]
    return {"items": items, "nextCursor":
        rows[limit-1][5].isoformat() + "|" + str(rows[limit-1][0])
        if len(rows) > limit else None}


def change_notification(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) != {"id", "action"}:
        raise ValueError("notification ID and action required")
    identifier = _id(payload["id"])
    action = payload["action"]
    assignments = {"read": "read_at = COALESCE(read_at, now())",
                   "unread": "read_at = NULL",
                   "dismiss": "dismissed_at = now()"}
    if not isinstance(action, str) or action not in assignments:
        raise ValueError("invalid notification action")
    # An idempotent retry must not create another row version or trigger wakeup.
    transition = {"read": " AND read_at IS NULL", "unread": " AND read_at IS NOT NULL",
                  "dismiss": ""}[action]
    with connection.cursor() as cur:
        cur.execute("UPDATE mobster_notification SET " + assignments[action] +
                    " WHERE recipient_id = %s AND notification_id = %s AND dismissed_at IS NULL" +
                    transition, (owner, identifier))
        # Same response for absent and another owner's ID.
    return {"accepted": True}
