"""Native comments: explicit moderation before public visibility."""
from __future__ import annotations
from datetime import datetime
from .notification_service import _id, emit_post_comment
from .feed_repository import ModeratorAccessDenied


def _eligible(cur, owner, post):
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
          AND ci.moderation_state = 'approved' AND ci.rights_state IN ('pending','cleared')
          AND ci.safety_state IN ('clean','unscanned') AND ci.availability_state = 'available'
          AND ci.deleted_at IS NULL AND a.account_status = 'active'
          AND NOT EXISTS (SELECT 1 FROM account_block b
            WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
               OR (b.blocker_account_id = a.account_id AND b.blocked_account_id = %s))
        FOR SHARE OF sp, ci, a""", (post, owner, owner))
    row = cur.fetchone()
    if row is None:
        raise ValueError("post unavailable")
    return str(row[0])


def _limit(limit):
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")


def _item(row):
    return {"commentId": str(row[0]), "authorId": str(row[1]),
            "authorName": row[2] or ("Mobster member" if row[3].startswith("m_") else row[3]),
            "body": row[4], "state": row[5], "createdAt": row[6].isoformat()}


def list_comments(connection, account_id, post_id, *, limit=20, cursor=None):
    owner, post = _id(account_id), _id(post_id)
    _limit(limit)
    boundary = ""
    params = [post, owner, owner, owner]
    if cursor is not None:
        try:
            stamp, identifier = cursor.split("|", 1)
            stamp = datetime.fromisoformat(stamp)
            if stamp.tzinfo is None:
                raise ValueError("invalid cursor")
            boundary = " AND (c.created_at, c.comment_id) < (%s, %s)"
            params.extend([stamp, _id(identifier)])
        except (ValueError, TypeError, AttributeError, OverflowError):
            raise ValueError("invalid comment cursor") from None
    with connection.cursor() as cur:
        _eligible(cur, owner, post)
        cur.execute("""SELECT c.comment_id, c.author_id, a.display_name, a.username,
                c.body, c.state, c.created_at FROM mobster_post_comment c
                JOIN fluxhub_account a ON a.account_id = c.author_id
                WHERE c.post_id = %s AND (c.state = 'approved' OR
                    (c.state = 'pending' AND c.author_id = %s))
                  AND a.account_status = 'active'
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id = %s AND b.blocked_account_id = c.author_id)
                       OR (b.blocked_account_id = %s AND b.blocker_account_id = c.author_id))"""
                + boundary + " ORDER BY c.created_at DESC, c.comment_id DESC LIMIT %s",
                params + [limit + 1])
        rows = cur.fetchall()
    return {"items": [_item(row) for row in rows[:limit]],
            "nextCursor": rows[limit-1][6].isoformat() + "|" + str(rows[limit-1][0])
            if len(rows) > limit else None}


def change_comment(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload, dict):
        raise ValueError("comment action required")
    action = payload.get("action")
    if action == "remove" and set(payload) == {"action","commentId"}:
        identifier = _id(payload["commentId"])
        with connection.cursor() as cur:
            cur.execute("""UPDATE mobster_post_comment SET state = 'removed', body = ''
                           WHERE author_id = %s AND comment_id = %s""", (owner, identifier))
        return {"accepted": True}
    if action != "create" or set(payload) != {"action","postId","commentId","body"}:
        raise ValueError("invalid comment action")
    post, identifier = _id(payload["postId"]), _id(payload["commentId"])
    body = payload["body"]
    if not isinstance(body, str) or not 1 <= len(body.strip()) <= 2000 or "\0" in body:
        raise ValueError("comment must contain 1 to 2000 characters")
    body = body.strip()
    with connection.cursor() as cur:
        _eligible(cur, owner, post)
        cur.execute("""INSERT INTO mobster_post_comment (comment_id, post_id, author_id, body)
                       VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    (identifier, post, owner, body))
        cur.execute("""SELECT state FROM mobster_post_comment
                       WHERE comment_id = %s AND author_id = %s AND post_id = %s AND body = %s""",
                    (identifier, owner, post, body))
        row = cur.fetchone()
        if not row:
            raise ValueError("comment submission unavailable")
    return {"commentId": identifier, "state": row[0]}


def _moderator(cur, reviewer):
    cur.execute("""SELECT 1 FROM fluxhub_moderator WHERE account_id = %s
                   AND active = TRUE AND can_review_content = TRUE""", (reviewer,))
    if not cur.fetchone():
        raise ModeratorAccessDenied("content moderation permission required")


def moderation_queue(connection, account_id, *, limit=25):
    reviewer = _id(account_id)
    _limit(limit)
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT comment_id, post_id, author_id, body, created_at
                       FROM mobster_post_comment WHERE state = 'pending' AND author_id <> %s
                       ORDER BY created_at, comment_id LIMIT %s""", (reviewer, limit))
        rows = cur.fetchall()
    return {"items": [{"commentId": str(r[0]), "postId": str(r[1]), "authorId": str(r[2]),
                       "body": r[3], "createdAt": r[4].isoformat()} for r in rows]}


def review_comment(connection, account_id, payload):
    reviewer = _id(account_id)
    if not isinstance(payload, dict) or set(payload) != {"commentId","decision"}:
        raise ValueError("commentId and decision required")
    identifier = _id(payload["commentId"])
    decision = payload["decision"]
    if decision not in ("approved","removed"):
        raise ValueError("invalid moderation decision")
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT post_id, author_id, state FROM mobster_post_comment
                       WHERE comment_id = %s FOR UPDATE""", (identifier,))
        row = cur.fetchone()
        if not row or row[2] != "pending":
            raise ValueError("comment is not awaiting review")
        post, author = str(row[0]), str(row[1])
        if author == reviewer:
            raise ModeratorAccessDenied("cannot review your own comment")
        recipient = _eligible(cur, author, post) if decision == "approved" else None
        cur.execute("""INSERT INTO mobster_comment_review (comment_id, reviewer_id, decision)
                       VALUES (%s, %s, %s)""", (identifier, reviewer, decision))
        cur.execute("""UPDATE mobster_post_comment SET state = %s,
                       body = CASE WHEN %s = 'removed' THEN '' ELSE body END
                       WHERE comment_id = %s""", (decision, decision, identifier))
    if recipient and recipient != author:
        emit_post_comment(connection, recipient, author, post)
    return {"commentId": identifier, "state": decision}
