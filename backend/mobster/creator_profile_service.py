"""Authenticated creator profile reads and updates."""
from __future__ import annotations

import re
import secrets
import uuid

from .auth_service import UsernameUnavailable
from .community_service import native_catalogue_filter
from .profile_media import PROFILE_PUBLIC_COUNT_SQL, profile_public_params


def get_account_profile(connection, account_id, *, header_only=False):
    try:
        account_id = str(uuid.UUID(str(account_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("valid account ID is required")
    with connection.cursor() as cur:
        cur.execute(
            """SELECT a.account_id, a.username, a.display_name, a.bio, a.avatar_url,
                      a.created_at,
                      (SELECT count(*) FROM account_follow f
                       JOIN fluxhub_account member ON member.account_id=f.follower_account_id
                       WHERE f.followed_account_id = a.account_id
                         AND member.account_status='active'
                         AND NOT EXISTS (SELECT 1 FROM account_block b
                           WHERE (b.blocker_account_id=a.account_id AND b.blocked_account_id=member.account_id)
                              OR (b.blocked_account_id=a.account_id AND b.blocker_account_id=member.account_id))) AS follower_count,
                      (SELECT count(*) FROM account_follow f
                       JOIN fluxhub_account member ON member.account_id=f.followed_account_id
                       WHERE f.follower_account_id = a.account_id
                         AND member.account_status='active'
                         AND NOT EXISTS (SELECT 1 FROM account_block b
                           WHERE (b.blocker_account_id=a.account_id AND b.blocked_account_id=member.account_id)
                              OR (b.blocked_account_id=a.account_id AND b.blocker_account_id=member.account_id))) AS following_count,
                      (""" + PROFILE_PUBLIC_COUNT_SQL + """) AS published_count
               FROM fluxhub_account a
               WHERE a.account_id = %s AND a.account_status = 'active'""",
            profile_public_params(account_id,account_id) + (account_id,),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("account not found")
        posts = []
        if not header_only:
            cur.execute(
                """SELECT c.content_id, c.title, c.media_type, c.mime_type, c.duration_ms,
                          c.published_at, c.view_count, c.is_short
                   FROM content_item c LEFT JOIN social_post sp ON sp.post_id=c.content_id
                   WHERE c.creator_account_id = %s
                     AND c.post_job IS NULL AND c.publication_state = 'published'
                     AND c.source_type IN ('social_post','catalogue_asset')
                     AND c.media_type IN ('text','image','video','audio')
                     AND NOT EXISTS (SELECT 1 FROM mobster_profile_avatar av
                         WHERE av.account_id=c.creator_account_id AND av.asset_id=c.content_id)
                     AND c.visibility = 'public'
                     AND (c.rights_state = 'cleared'
                          OR (c.source_type = 'social_post' AND c.rights_state = 'pending'))
                     AND c.moderation_state = 'approved'
                     AND c.safety_state IN ('clean','unscanned')
                     AND c.availability_state = 'available'
                     AND c.deleted_at IS NULL
                     AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
                     """ + native_catalogue_filter + """
                   ORDER BY c.published_at DESC, c.content_id DESC
                   LIMIT 30""",
                (account_id,),
            )
            posts = cur.fetchall()
    from .creator_assets import avatar_id
    result = {
        "accountId": str(row[0]),
        "avatarAssetId": avatar_id(connection, account_id),
        "username": "" if row[1].startswith("m_") else row[1],
        "displayName": row[2] or ("" if row[1].startswith("m_") else row[1]) or "Mobster member",
        "bio": row[3] or "",
        "followerCount": int(row[6]),
        "followingCount": int(row[7]),
        "publishedCount": int(row[8]),
    }
    if header_only:
        return result
    result.update({
        "avatarUrl": row[4],
        "createdAt": row[5].isoformat() if row[5] else None,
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
    })
    return result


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

 
def claim_account_username(connection, account_id, username):
    try:
        account_id = str(uuid.UUID(str(account_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("valid account ID is required")
    username = normalize_claim(username)

    try:
        with connection.cursor() as cur:
            cur.execute(
                """SELECT username, display_name, bio, avatar_url, created_at
                   FROM fluxhub_account
                   WHERE account_id = %s AND account_status = 'active'
                   FOR UPDATE""",
                (account_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("account not found")
            current_username = row[0]
            if current_username != username and not current_username.startswith("m_"):
                raise ValueError("username has already been claimed")
            if current_username != username:
                cur.execute(
                    """UPDATE fluxhub_account
                       SET username = %s, updated_at = now()
                       WHERE account_id = %s AND account_status = 'active'
                       RETURNING account_id, username, display_name, bio, avatar_url, created_at""",
                    (username, account_id),
                )
                row = cur.fetchone()
                if not row:
                    raise ValueError("account not found")
            else:
                row = (account_id, current_username, row[1], row[2], row[3], row[4])
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505" or getattr(exc, "pgcode", None) == "23505":
            raise UsernameUnavailable("username unavailable") from None
        raise
    return {
        "accountId": str(row[0]),
        "username": row[1],
        "displayName": row[2] or row[1],
        "bio": row[3] or "",
        "avatarUrl": row[4],
        "createdAt": row[5].isoformat() if row[5] else None,
    }


def normalize_claim(username):
    if not isinstance(username, str):
        raise ValueError("username is required")
    username = username.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9_]{3,32}", username):
        raise ValueError("username must be 3-32 letters, digits or underscores")
    if username.startswith("m_"):
        raise ValueError("this username prefix is reserved")
    return username


def username_availability(connection, username):
    username = normalize_claim(username)
    candidates = [username] + [username[:26] + "_" + str(suffix) for suffix in
                               sorted(secrets.SystemRandom().sample(range(10000, 100000), 5))]
    with connection.cursor() as cursor:
        cursor.execute("SELECT username FROM fluxhub_account WHERE username = ANY(%s)", (candidates,))
        taken = {row[0] for row in cursor.fetchall()}
    return {"available": username not in taken,
            "suggestions": [name for name in candidates[1:] if name not in taken][:3] if username in taken else []}
