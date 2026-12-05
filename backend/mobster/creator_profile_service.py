"""Authenticated creator profile reads and updates."""
from __future__ import annotations

import uuid


def get_account_profile(connection, account_id):
    try:
        account_id = str(uuid.UUID(str(account_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("valid account ID is required")
    with connection.cursor() as cur:
        cur.execute(
            """SELECT a.account_id, a.username, a.display_name, a.bio, a.avatar_url,
                      a.created_at,
                      (SELECT count(*) FROM account_follow f
                       WHERE f.followed_account_id = a.account_id) AS follower_count,
                      (SELECT count(*) FROM account_follow f
                       WHERE f.follower_account_id = a.account_id) AS following_count,
                      (SELECT count(*) FROM content_item c
                       WHERE c.creator_account_id = a.account_id
                         AND c.publication_state = 'published'
                         AND c.visibility = 'public'
                         AND (c.rights_state = 'cleared'
                              OR (c.source_type = 'social_post' AND c.rights_state = 'pending'))
                         AND c.moderation_state = 'approved'
                         AND c.safety_state = 'clean'
                         AND c.availability_state = 'available'
                         AND c.deleted_at IS NULL) AS published_count
               FROM fluxhub_account a
               WHERE a.account_id = %s AND a.account_status = 'active'""",
            (account_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("account not found")
        cur.execute(
            """SELECT content_id, title, media_type, mime_type, duration_ms,
                      published_at, view_count, is_short
               FROM content_item
               WHERE creator_account_id = %s
                 AND publication_state = 'published'
                 AND visibility = 'public'
                 AND (rights_state = 'cleared'
                      OR (source_type = 'social_post' AND rights_state = 'pending'))
                 AND moderation_state = 'approved'
                 AND safety_state = 'clean'
                 AND availability_state = 'available'
                 AND deleted_at IS NULL
               ORDER BY published_at DESC, content_id DESC
               LIMIT 30""",
            (account_id,),
        )
        posts = cur.fetchall()
    return {
        "accountId": str(row[0]),
        "username": row[1],
        "displayName": row[2] or row[1],
        "bio": row[3] or "",
        "avatarUrl": row[4],
        "createdAt": row[5].isoformat() if row[5] else None,
        "followerCount": int(row[6]),
        "followingCount": int(row[7]),
        "publishedCount": int(row[8]),
        "posts": [{
            "contentId": str(post[0]),
            "title": post[1],
            "mediaType": post[2],
            "mimeType": post[3],
            "durationMs": int(post[4]),
            "publishedAt": post[5].isoformat() if post[5] else None,
            "viewCount": int(post[6]),
            "isShort": bool(post[7]),
        } for post in posts],
    }


def update_account_profile(connection, account_id, *, display_name, bio):
    try:
        account_id = str(uuid.UUID(str(account_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("valid account ID is required")
    if not isinstance(display_name, str) or not isinstance(bio, str):
        raise ValueError("displayName and bio must be strings")
    display_name = display_name.strip()
    bio = bio.strip()
    if len(display_name) > 80:
        raise ValueError("displayName must be at most 80 characters")
    if len(bio) > 500:
        raise ValueError("bio must be at most 500 characters")
    with connection.cursor() as cur:
        cur.execute(
            """UPDATE fluxhub_account
               SET display_name = %s, bio = %s, updated_at = now()
               WHERE account_id = %s AND account_status = 'active'
               RETURNING account_id, username, display_name, bio, avatar_url, created_at""",
            (display_name, bio, account_id),
        )
        row = cur.fetchone()
    if not row:
        raise ValueError("account not found")
    return {
        "accountId": str(row[0]),
        "username": row[1],
        "displayName": row[2] or row[1],
        "bio": row[3] or "",
        "avatarUrl": row[4],
        "createdAt": row[5].isoformat() if row[5] else None,
    }
