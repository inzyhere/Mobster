"""Native public text posts and owner text/media submissions.

Public listings use the same moderation, rights and safety gates as discovery.
The owner listing includes the owner's pending submissions and their real status.
"""
from __future__ import annotations
import uuid
from datetime import datetime


def list_text_posts(connection, account_id, *, own=False, limit=20, cursor=None):
    account_id = str(uuid.UUID(str(account_id)))
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    if own:
        where = "sp.creator_account_id = %s"
        params = [account_id]
    else:
        where = """sp.post_type = 'text' AND sp.visibility = 'public' AND ci.visibility = 'public'
            AND ci.publication_state = 'published'
            AND ci.moderation_state = 'approved'
            AND ci.rights_state IN ('pending', 'cleared')
            AND ci.safety_state = 'clean' AND ci.availability_state = 'available'
            AND NOT EXISTS (SELECT 1 FROM account_block b
                WHERE (b.blocker_account_id = %s AND b.blocked_account_id = sp.creator_account_id)
                   OR (b.blocked_account_id = %s AND b.blocker_account_id = sp.creator_account_id))"""
        params = [account_id, account_id]
    if cursor is not None:
        try:
            stamp_text, post_id = cursor.split("|", 1)
            stamp = datetime.fromisoformat(stamp_text)
            if stamp.tzinfo is None:
                raise ValueError("invalid timestamp")
            post_id = str(uuid.UUID(post_id))
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            raise ValueError("invalid community cursor") from exc
        where += " AND (sp.created_at, sp.post_id) < (%s, %s)"
        params.extend([stamp, post_id])
    params.append(limit + 1)
    with connection.cursor() as cur:
        cur.execute("""SELECT sp.post_id, sp.creator_account_id, a.username,
                   a.display_name, sp.body_text, sp.created_at, sp.visibility,
                   ci.moderation_state, ci.publication_state,
                   EXISTS (SELECT 1 FROM account_follow f
                           WHERE f.follower_account_id = %s
                             AND f.followed_account_id = sp.creator_account_id),
                   EXISTS (SELECT 1 FROM feed_item_feedback f
                           WHERE f.account_id = %s AND f.content_id = sp.post_id
                             AND f.feedback_type = 'like' AND f.is_active),
                   (SELECT count(*) FROM feed_item_feedback f
                    WHERE f.content_id = sp.post_id AND f.feedback_type = 'like' AND f.is_active),
                   sp.post_type, sp.attachment_content_id
                   FROM social_post sp
                   JOIN content_item ci ON ci.content_id = sp.post_id
                   JOIN fluxhub_account a ON a.account_id = sp.creator_account_id
                   WHERE sp.publication_state = 'published'
                     AND ci.deleted_at IS NULL AND a.account_status = 'active' AND """
                    + where + " ORDER BY sp.created_at DESC, sp.post_id DESC LIMIT %s", [account_id, account_id] + params)
        rows = cur.fetchall()
    items = [{"postId": str(r[0]), "authorId": str(r[1]), "username": "" if r[2].startswith("m_") else r[2],
              "displayName": r[3] or ("Mobster member" if r[2].startswith("m_") else r[2]), "body": r[4],
              "createdAt": r[5].isoformat(), "visibility": r[6],
              "moderationState": r[7], "publicationState": r[8],
              "following": bool(r[9]), "liked": bool(r[10]), "likeCount": int(r[11]),
              "postType": r[12], "attachmentContentId": str(r[13]) if r[13] else None} for r in rows[:limit]]
    return {"items": items, "nextCursor":
            rows[limit-1][5].isoformat() + "|" + str(rows[limit-1][0])
            if len(rows) > limit else None}
