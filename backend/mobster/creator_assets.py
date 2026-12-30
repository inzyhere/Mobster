"""Approved creator media and owner-selected avatars; no external avatar URLs."""
from __future__ import annotations
from datetime import datetime
from urllib.parse import urlsplit
from .relationship_service import _id, _visible

PUBLIC_MEDIA_GATE = """c.source_type = 'catalogue_asset'
    AND c.media_type IN ('image','video','audio')
    AND c.visibility = 'public' AND c.publication_state = 'published'
    AND c.rights_state = 'cleared' AND c.moderation_state = 'approved'
    AND c.safety_state IN ('clean','unscanned') AND c.availability_state = 'available'
    AND c.deleted_at IS NULL"""
ASSET_GATE = PUBLIC_MEDIA_GATE + " AND c.post_job IS NULL"
# Profile-only assets are private catalogue rows published by the dedicated
# verified JPEG pipeline. Ordinary private media must never become an avatar.
AVATAR_GATE = """c.source_type = 'catalogue_asset' AND c.post_job IS NULL
    AND c.publication_state = 'published'
    AND c.rights_state = 'cleared' AND c.moderation_state = 'approved'
    AND c.safety_state IN ('clean','unscanned') AND c.availability_state = 'available'
    AND c.deleted_at IS NULL AND c.media_type = 'image'
    AND c.mime_type IN ('image/jpeg','image/png','image/webp')
    AND EXISTS (SELECT 1 FROM fluxhub_upload_session u WHERE u.content_id = c.content_id
        AND u.creator_account_id = c.creator_account_id
        AND u.state = 'verified' AND u.actual_size_bytes BETWEEN 1 AND 524288
        AND (c.visibility = 'public' OR (c.visibility = 'private' AND u.visibility = 'private'
            AND c.mime_type = 'image/jpeg' AND u.actual_size_bytes <= 46080
            AND EXISTS (SELECT 1 FROM content_asset_rights_declaration d
                WHERE d.content_id=c.content_id AND d.creator_account_id=c.creator_account_id
                  AND d.review_state='self_attested' AND d.attested=TRUE
                  AND d.rights_basis='authorized'
                  AND d.statement_version='2026-12-27-profile-avatar-self-attested'))))"""


# Both the individual lookup and the follow inbox projection must use the
# exact same owner-bound asset join and existing RLS/eligibility predicate.
AVATAR_LOOKUP = """SELECT c.content_id FROM mobster_profile_avatar av
    JOIN content_item c ON c.content_id = av.asset_id AND c.creator_account_id = av.account_id"""


def avatar_id(connection, account_id):
    with connection.cursor() as cur:
        cur.execute(AVATAR_LOOKUP + " WHERE av.account_id = %s AND " + AVATAR_GATE, (_id(account_id),))
        row = cur.fetchone()
    return str(row[0]) if row else None


def set_avatar(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) != {"assetId"}:
        raise ValueError("assetId required")
    raw = payload["assetId"]
    with connection.cursor() as cur:
        if raw is None:
            cur.execute("DELETE FROM mobster_profile_avatar WHERE account_id = %s", (owner,))
            return {"avatarAssetId": None}
        asset = _id(raw)
        cur.execute("""SELECT c.content_id FROM content_item c
            WHERE c.content_id = %s AND c.creator_account_id = %s AND """
            + AVATAR_GATE + " FOR SHARE OF c", (asset, owner))
        if not cur.fetchone():
            raise ValueError("choose your verified profile JPEG, PNG or WebP")
        cur.execute("""INSERT INTO mobster_profile_avatar (account_id, asset_id)
            VALUES (%s, %s) ON CONFLICT (account_id)
            DO UPDATE SET asset_id = EXCLUDED.asset_id, updated_at = now()""", (owner, asset))
    return {"avatarAssetId": asset}


def list_assets(connection, account_id, creator_id, *, limit=20, cursor=None):
    owner, creator = _id(account_id), _id(creator_id)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    params = [creator, owner, owner]
    boundary = ""
    if cursor is not None:
        try:
            stamp, identifier = cursor.split("|", 1)
            stamp = datetime.fromisoformat(stamp)
            if stamp.tzinfo is None:
                raise ValueError("invalid timestamp")
            params.extend([stamp, _id(identifier)])
            boundary = " AND (c.published_at, c.content_id) < (%s, %s)"
        except (ValueError, TypeError, AttributeError, OverflowError):
            raise ValueError("invalid asset cursor") from None
    with connection.cursor() as cur:
        _visible(cur, owner, creator)
        cur.execute("""SELECT c.content_id, c.title, c.media_type, c.published_at, c.duration_ms, c.is_short
            FROM content_item c JOIN fluxhub_account a ON a.account_id = c.creator_account_id
            WHERE c.creator_account_id = %s AND a.account_status = 'active'
              AND NOT EXISTS (SELECT 1 FROM account_block b
                WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                   OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))
              AND """ + ASSET_GATE + boundary +
            " ORDER BY c.published_at DESC, c.content_id DESC LIMIT %s", params + [limit + 1])
        rows = cur.fetchall()
    return {"items": [{"assetId": str(r[0]), "title": r[1], "mediaType": r[2],
                      "publishedAt": r[3].isoformat(), "durationMs": int(r[4] or 0),
                      "isShort": r[2] == "video" and bool(r[5])} for r in rows[:limit]],
            "nextCursor": rows[limit-1][3].isoformat() + "|" + str(rows[limit-1][0])
            if len(rows) > limit else None}


def resolve_asset(connection, account_id, asset_id, delivery, *, include_thumbnail=False, include_caption=False, include_qualities=False, quality=None, adaptive_secret=None):
    owner, asset = _id(account_id), _id(asset_id)
    with connection.cursor() as cur:
        cur.execute("""SELECT c.media_type, c.mime_type FROM content_item c
            JOIN fluxhub_account a ON a.account_id = c.creator_account_id
            WHERE c.content_id = %s AND a.account_status = 'active'
              AND NOT EXISTS (SELECT 1 FROM account_block b
                WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                   OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))
              AND """ + ASSET_GATE, (asset, owner, owner))
        row = cur.fetchone()
    if delivery is None:
        return None
    avatar_only = False
    if not row:
        with connection.cursor() as cur:
            cur.execute("""SELECT c.media_type,c.mime_type FROM mobster_profile_avatar av
                JOIN content_item c ON c.content_id=av.asset_id AND c.creator_account_id=av.account_id
                JOIN fluxhub_account creator ON creator.account_id=av.account_id AND creator.account_status='active'
                JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
                WHERE c.content_id=%s AND c.visibility='private'
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=viewer.account_id AND b.blocked_account_id=creator.account_id)
                       OR (b.blocked_account_id=viewer.account_id AND b.blocker_account_id=creator.account_id))
                  AND """ + AVATAR_GATE, (owner, asset))
            row = cur.fetchone()
        avatar_only = row is not None
    if not row:
        # Older gallery clients resolve subsequent images by asset ID. Require
        # the same live parent authorization as the indexed grant on that path.
        from .community_service import resolve_post_media
        with connection.cursor() as cur:
            cur.execute("""SELECT p.post_id, array_position(array_prepend(p.attachment_content_id,
                            p.extra_image_ids),c.content_id)-1
                FROM content_item c JOIN social_post_idempotency i ON c.creator_account_id=i.creator_account_id
                    AND c.post_job::text=i.idempotency_key
                JOIN social_post p ON p.post_id=i.post_id WHERE c.content_id=%s""", (asset,))
            parent = cur.fetchone()
        if not parent or parent[1] is None:
            return None
        grant = resolve_post_media(connection,owner,parent[0],delivery,position=parent[1],
            include_thumbnail=include_thumbnail,include_caption=include_caption,include_qualities=include_qualities,
            quality=quality,adaptive_secret=adaptive_secret)
        if grant and grant["attachmentContentId"] == asset:
            return dict(grant,assetId=asset)
        return None
    kind, mime = row
    if avatar_only:
        url = delivery.resolve_published_asset(connection, asset, purpose="media", expires_in_seconds=300,
            feed_item={"sourceType": "profile_avatar", "contentId": asset, "mediaType": kind}, account_id=owner)
        if not isinstance(url, str) or len(url) > 4096:
            return None
        try:
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
                return None
        except ValueError:
            return None
        return {"assetId": asset, "mediaType": kind, "mimeType": mime, "url": url, "expiresInSeconds": 300}
    from .media_delivery import playback_grant_scope
    delivery = playback_grant_scope(delivery, connection, asset,
        {"sourceType": "catalogue_asset", "contentId": asset, "mediaType": kind}, owner)
    url = delivery.resolve_published_asset(connection, asset, purpose="media", expires_in_seconds=300,
        feed_item={"sourceType": "catalogue_asset", "contentId": asset, "mediaType": kind},
        account_id=owner)
    if not isinstance(url, str) or len(url) > 4096:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
            return None
    except ValueError:
        return None
    result = {"assetId": asset, "mediaType": kind, "mimeType": mime, "url": url, "expiresInSeconds": 300}
    if (include_qualities or quality is not None) and kind == "video":
        from .video_rendition import add_quality_grant
        add_quality_grant(connection,delivery,result,asset,
            {"sourceType":"catalogue_asset","contentId":asset,"mediaType":kind},owner,quality)
    if adaptive_secret is not None and kind == "video":
        from .hls_delivery import add_adaptive_grant
        add_adaptive_grant(connection,delivery,result,asset,
            {"sourceType":"catalogue_asset","contentId":asset,"mediaType":kind},owner,adaptive_secret)
    if include_caption and kind == "video":
        from .video_caption import optional_caption
        result["caption"] = optional_caption(connection, asset, owner)
    if include_thumbnail and kind in {"video", "audio"}:
        from .video_thumbnail import optional_thumbnail_url
        result["thumbnailUrl"] = optional_thumbnail_url(connection, delivery, asset,
            {"sourceType":"catalogue_asset","contentId":asset,"mediaType":kind},owner)
    return result
