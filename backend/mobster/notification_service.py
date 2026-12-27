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
                    AND n.kind IN ('new_follower','post_like','post_comment','comment_reply','comment_like','creator_publication','creator_live','post_mention','comment_mention','post_share','shared_with_you')
                    AND a.account_status = 'active'
                    AND ((n.kind = 'new_follower' AND EXISTS (
                        SELECT 1 FROM account_follow f
                        WHERE f.follower_account_id = n.actor_id AND f.followed_account_id = n.recipient_id
                    )) OR (n.kind='creator_live' AND mobster_live_notice_visible(n.room_id,n.recipient_id,n.actor_id)) OR (n.kind='creator_publication' AND mobster_publication_notice_visible(n.post_id,n.recipient_id,n.actor_id)) OR (n.kind='comment_like' AND mobster_comment_like_visible(n.comment_id,n.recipient_id,n.actor_id))
                    OR (n.kind IN ('post_comment','comment_reply','comment_mention') AND n.comment_id IS NOT NULL
                      AND mobster_activity_comment_visible(n.comment_id,n.recipient_id,n.actor_id,n.kind))
                    OR (n.kind='shared_with_you' AND mobster_activity_content_visible(n.post_id,n.recipient_id,n.actor_id))
                    OR (n.kind='post_share' AND mobster_activity_content_visible(n.post_id,n.recipient_id,n.actor_id)
                      AND EXISTS (SELECT 1 FROM content_item ci WHERE ci.content_id=n.post_id AND ci.creator_account_id=n.recipient_id))
                    OR (n.kind='post_mention' AND mobster_activity_content_visible(n.post_id,n.recipient_id,n.actor_id)
                      AND EXISTS (SELECT 1 FROM content_item ci WHERE ci.content_id=n.post_id AND ci.creator_account_id=n.actor_id))
                    OR (n.kind='post_like' AND mobster_activity_content_visible(n.post_id,n.recipient_id,n.actor_id)
                      AND EXISTS (SELECT 1 FROM content_item ci JOIN feed_item_feedback f ON f.content_id=ci.content_id
                          WHERE ci.content_id=n.post_id AND ci.creator_account_id=n.recipient_id
                            AND f.account_id=n.actor_id AND f.feedback_type='like' AND f.is_active))
                    OR EXISTS (
                        SELECT 1 FROM social_post sp
                        JOIN content_item ci ON ci.content_id = sp.post_id
                         WHERE sp.post_id = n.post_id
                          AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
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


def _notification_rows(connection, owner, boundary, params, limit):
    # Avatar IDs are approved creator assets, not arbitrary URLs. Media access
    # is checked separately by the existing authenticated asset grant endpoint.
    from .creator_assets import ASSET_GATE, AVATAR_GATE
    with connection.cursor() as cur:
        cur.execute("""SELECT n.notification_id, n.actor_id, a.display_name,
                       a.username, n.kind, n.created_at, n.read_at,
                       COALESCE(n.post_id,(SELECT c.post_id FROM mobster_post_comment c
                           WHERE c.comment_id=n.comment_id)),
                       n.comment_id, n.room_id,
                       (SELECT c.content_id FROM mobster_profile_avatar av JOIN content_item c
                        ON c.content_id=av.asset_id AND c.creator_account_id=av.account_id
                        WHERE av.account_id=a.account_id AND """ + AVATAR_GATE + """),
                       EXISTS (SELECT 1 FROM mobster_discussion_target t
                         WHERE t.target_id=COALESCE(n.post_id,(SELECT c.post_id FROM mobster_post_comment c
                           WHERE c.comment_id=n.comment_id)) AND t.external_key IS NOT NULL),
                       (SELECT LEFT(ci.title,160) FROM content_item ci
                         WHERE ci.content_id=COALESCE(n.post_id,(SELECT c.post_id FROM mobster_post_comment c
                           WHERE c.comment_id=n.comment_id))),
                       (SELECT LEFT(c.body,200) FROM mobster_post_comment c
                         WHERE c.comment_id=n.comment_id AND c.state='approved') """
                    + _VISIBLE_INBOX + boundary
                    + " ORDER BY n.created_at DESC, n.notification_id DESC LIMIT %s", params + [limit])
        return cur.fetchall()


def _notification_item(r):
    return {"id": str(r[0]), "actorId": str(r[1]),
            "actorName": r[2] or ("Mobster member" if r[3].startswith("m_") else r[3]),
            "actorUsername": "" if r[3].startswith("m_") else r[3],
            "kind": r[4], "createdAt": r[5].isoformat(), "read": r[6] is not None,
            "postId": str(r[7]) if r[7] else None,
            "commentId": str(r[8]) if r[8] else None,
            "roomId": str(r[9]) if r[9] else None,
            "avatarAssetId": str(r[10]) if r[10] else None,
            "externalDiscussion": bool(r[11]),
            "contentTitle": r[12] or "",
            "commentPreview": r[13] or ""}


def notification_detail(connection, account_id, identifier):
    owner, identifier = _id(account_id), _id(identifier)
    rows = _notification_rows(connection, owner, " AND n.notification_id = %s",
                              [owner, identifier], 1)
    # No cross-account existence signal; unread and read visible entries work.
    if not rows:
        return {"item": None}
    item = _notification_item(rows[0])
    if item["roomId"]:
        from .native_live_grants import viewer_access_enabled
        if not viewer_access_enabled(item["roomId"]):
            return {"item": None}
        with connection.cursor() as cur:
            cur.execute("""SELECT r.content_id,c.title,r.scheduled_start,r.scheduled_end
                FROM native_live_room r JOIN content_item c ON c.content_id=r.content_id
                WHERE r.room_id=%s AND mobster_live_notice_visible(r.room_id,%s,%s)""",
                (item["roomId"],owner,item["actorId"]))
            room = cur.fetchone()
        if not room:
            return {"item": None}
        item["room"] = {"roomId":item["roomId"],"feedItemId":item["roomId"],"contentId":str(room[0]),
            "creatorId":item["actorId"],"creatorName":item["actorName"],"title":room[1],
            "scheduledStart":room[2].isoformat(),"scheduledEnd":room[3].isoformat(),
            "sourceType":"native_live_room","mediaType":"video","liveState":"live",
            "statusSource":"trusted_room_state","playbackPolicy":"unavailable",
            "viewerAccess":True,"mediaUrl":None,"thumbnailUrl":None}
    return {"item": item}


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
    rows = _notification_rows(connection, owner, boundary, params, limit+1)
    return {"items": [_notification_item(r) for r in rows[:limit]], "nextCursor":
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

def share_public_post(connection, account_id, payload):
    import re
    if not isinstance(payload, dict) or set(payload)!={"postId","username"}:
        raise ValueError("postId and username required")
    actor, post = _id(account_id), _id(payload["postId"])
    handle = payload["username"]
    if not isinstance(handle,str) or not re.fullmatch(r"[a-zA-Z0-9_]{3,32}",handle):
        raise ValueError("invalid username")
    with connection.cursor() as cur:
        cur.execute("SELECT mobster_share_public_post(%s,%s,%s)",(actor,post,handle.lower()))
        if not cur.fetchone()[0]:
            raise ValueError("sharing unavailable for this recipient or post")
    return {"accepted":True}
