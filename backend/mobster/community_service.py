"""Native public community and owner submissions.

Public listings use the same moderation, rights and safety gates as discovery.
The owner listing includes the owner's pending submissions and their real status.
"""
from __future__ import annotations
import uuid
from datetime import datetime


# Shared by public profile counts and the public listing.
PUBLIC_POST_VISIBILITY = """sp.visibility = 'public' AND ci.visibility = 'public'
            AND (sp.post_type = 'text' OR (ci.rights_state = 'cleared' AND EXISTS (
                SELECT 1 FROM content_item asset
                WHERE asset.content_id = sp.attachment_content_id
                  AND asset.creator_account_id = sp.creator_account_id
                  AND asset.source_type = 'catalogue_asset'
                  AND asset.media_type = sp.post_type
                  AND asset.visibility = 'public' AND asset.publication_state = 'published'
                  AND asset.rights_state = 'cleared' AND asset.moderation_state = 'approved'
                  AND asset.safety_state IN ('clean','unscanned') AND asset.availability_state = 'available'
                  AND asset.deleted_at IS NULL)))
            AND ci.publication_state = 'published'
            AND ci.moderation_state = 'approved'
            AND ci.rights_state IN ('pending', 'cleared')
            AND ci.safety_state IN ('clean','unscanned') AND ci.availability_state = 'available'
            AND NOT EXISTS (SELECT 1 FROM account_block b
                WHERE (b.blocker_account_id = %s AND b.blocked_account_id = sp.creator_account_id)
                   OR (b.blocked_account_id = %s AND b.blocker_account_id = sp.creator_account_id))"""


def list_text_posts(connection, account_id, *, own=False, limit=20, cursor=None, creator_id=None, details=False):
    from .community_reactions import public_post_like_count_sql
    account_id = str(uuid.UUID(str(account_id)))
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    if own:
        where = "sp.creator_account_id = %s"
        params = [account_id]
    else:
        where = PUBLIC_POST_VISIBILITY
        params = [account_id, account_id]
    if creator_id is not None:
        if own:
            raise ValueError("creator filter requires public visibility")
        creator_id = str(uuid.UUID(str(creator_id)))
        where += " AND sp.creator_account_id = %s"
        params.append(creator_id)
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
                   """ + public_post_like_count_sql("sp.post_id") + """,
                   sp.post_type, sp.attachment_content_id, ci.is_short
                   FROM social_post sp
                   JOIN content_item ci ON ci.content_id = sp.post_id
                   JOIN fluxhub_account a ON a.account_id = sp.creator_account_id
                   WHERE sp.publication_state = 'published'
                     AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
                     AND ci.deleted_at IS NULL AND a.account_status = 'active' AND """
                    + where + " ORDER BY sp.created_at DESC, sp.post_id DESC LIMIT %s", [account_id, account_id, account_id, account_id] + params)
        rows = cur.fetchall()
    items = [{"postId": str(r[0]), "authorId": str(r[1]), "username": "" if r[2].startswith("m_") else r[2],
              "displayName": r[3] or ("Mobster member" if r[2].startswith("m_") else r[2]), "body": r[4],
              "createdAt": r[5].isoformat(), "visibility": r[6],
              "moderationState": r[7], "publicationState": r[8],
              "following": bool(r[9]), "liked": bool(r[10]), "likeCount": int(r[11]),
              "postType": r[12], "attachmentContentId": str(r[13]) if r[13] else None,
              "isShort": bool(r[14])} for r in rows[:limit]]
    if details:
        annotate_posts(connection, account_id, items)
    return {"items": items, "nextCursor":
            rows[limit-1][5].isoformat() + "|" + str(rows[limit-1][0])
            if len(rows) > limit else None}


def resolve_post_media(connection, account_id, post_id, delivery, *, position=0, include_thumbnail=False, include_caption=False, include_qualities=False, quality=None, adaptive_secret=None):
    """Resolve a stable public post ID to a short-lived grant, only on demand."""
    from urllib.parse import urlsplit
    owner, post = str(uuid.UUID(str(account_id))), str(uuid.UUID(str(post_id)))
    if type(position) is not int or not 0 <= position < 10:
        raise ValueError("invalid attachment position")
    with connection.cursor() as cur:
        cur.execute("""SELECT asset.content_id, asset.media_type, asset.mime_type
            FROM social_post sp JOIN content_item p ON p.content_id = sp.post_id
            JOIN content_item asset ON asset.content_id =
              (array_prepend(sp.attachment_content_id,sp.extra_image_ids))[%s]
            JOIN content_item cover ON cover.content_id=sp.attachment_content_id
            JOIN fluxhub_account a ON a.account_id = sp.creator_account_id
            WHERE sp.post_id = %s AND sp.post_type IN ('image','video','audio')
              AND sp.visibility = 'public' AND sp.publication_state = 'published'
              AND p.visibility = 'public' AND p.publication_state = 'published'
              AND p.rights_state = 'cleared' AND p.moderation_state = 'approved'
              AND p.safety_state IN ('clean','unscanned') AND p.availability_state = 'available'
              AND p.deleted_at IS NULL AND a.account_status = 'active'
              AND asset.creator_account_id = sp.creator_account_id
              AND cover.creator_account_id=sp.creator_account_id AND cover.media_type=sp.post_type
              AND cover.source_type='catalogue_asset' AND cover.visibility='public'
              AND cover.publication_state='published' AND cover.moderation_state='approved'
              AND cover.safety_state IN ('clean','unscanned') AND cover.rights_state='cleared'
              AND cover.availability_state='available' AND cover.deleted_at IS NULL
              AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
              AND asset.source_type='catalogue_asset' AND asset.visibility='public'
              AND asset.publication_state='published' AND asset.moderation_state='approved'
              AND asset.safety_state IN ('clean','unscanned') AND asset.rights_state='cleared'
              AND asset.availability_state='available' AND asset.deleted_at IS NULL
              AND NOT EXISTS (SELECT 1 FROM account_block b
                WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
                   OR (b.blocked_account_id = %s AND b.blocker_account_id = a.account_id))""",
            (position + 1, post, owner, owner))
        row = cur.fetchone()
    if not row or delivery is None:
        return None
    asset, kind, mime = row
    from .media_delivery import playback_grant_scope
    delivery = playback_grant_scope(delivery, connection, str(asset),
        {"sourceType": "social_post", "contentId": post, "mediaType": kind}, owner)
    url = delivery.resolve_published_asset(
        connection, str(asset), purpose="media", expires_in_seconds=300,
        feed_item={"sourceType": "social_post", "contentId": post, "mediaType": kind},
        account_id=owner)
    if not isinstance(url, str) or len(url) > 4096:
        return None
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
        return None
    result = {"postId": post, "position": position, "attachmentContentId": str(asset), "mediaType": kind, "mimeType": mime, "url": url,
              "expiresInSeconds": 300}
    if (include_qualities or quality is not None) and kind == "video":
        from .video_rendition import add_quality_grant
        add_quality_grant(connection,delivery,result,str(asset),
            {"sourceType":"social_post","contentId":post,"mediaType":kind},owner,quality)
    if adaptive_secret is not None and kind == "video":
        from .hls_delivery import add_adaptive_grant
        add_adaptive_grant(connection,delivery,result,str(asset),
            {"sourceType":"social_post","contentId":post,"mediaType":kind},owner,adaptive_secret)
    if include_caption and kind == "video":
        from .video_caption import optional_caption
        result["caption"] = optional_caption(connection, str(asset), owner)
    if include_thumbnail and kind in {"video", "audio"}:
        from .video_thumbnail import optional_thumbnail_url
        result["thumbnailUrl"] = optional_thumbnail_url(connection, delivery, str(asset),
            {"sourceType":"social_post","contentId":post,"mediaType":kind},owner)
    return result


# Suppress individual assets represented by published posts before limiting the page.
native_catalogue_filter = """
    AND (c.source_type <> 'catalogue_asset' OR NOT EXISTS (
        SELECT 1 FROM social_post p JOIN content_item post ON post.content_id=p.post_id
        WHERE p.creator_account_id=c.creator_account_id
          AND p.visibility='public' AND p.publication_state='published'
          AND post.publication_state='published' AND post.moderation_state='approved'
          AND post.rights_state='cleared' AND post.deleted_at IS NULL
          AND post.availability_state='available' AND post.safety_state IN ('clean','unscanned')
          AND mobster_gallery_ready(p.creator_account_id,p.extra_image_ids)
          AND EXISTS (SELECT 1 FROM content_item cover
              WHERE cover.content_id=p.attachment_content_id
                AND cover.creator_account_id=p.creator_account_id AND cover.media_type=p.post_type
                AND cover.source_type='catalogue_asset' AND cover.publication_state='published'
                AND cover.visibility='public' AND cover.rights_state='cleared'
                AND cover.moderation_state='approved' AND cover.safety_state IN ('clean','unscanned')
                AND cover.availability_state='available' AND cover.deleted_at IS NULL)
          AND (p.attachment_content_id=c.content_id OR
               (cardinality(p.extra_image_ids)>0 AND p.extra_image_ids @> ARRAY[c.content_id]))))
    AND (sp.attachment_content_id IS NULL OR EXISTS (
        SELECT 1 FROM content_item asset WHERE asset.content_id=sp.attachment_content_id
          AND asset.creator_account_id=sp.creator_account_id AND asset.media_type=sp.post_type
          AND asset.source_type='catalogue_asset' AND asset.publication_state='published'
          AND asset.rights_state='cleared' AND asset.moderation_state='approved'
          AND asset.safety_state IN ('clean','unscanned') AND asset.availability_state='available'
          AND asset.deleted_at IS NULL AND (sp.visibility <> 'public' OR asset.visibility='public')))
"""


def annotate_posts(connection, account_id, items):
    """Batch viewer state for a ranked page. Return stable IDs only."""
    from .creator_assets import ASSET_GATE, AVATAR_GATE
    from .comment_service import public_comment_count_sql, owner_pending_comment_count_sql
    from .community_reactions import public_post_like_count_sql
    by_id = {item.get("contentId") or item.get("postId") or item.get("assetId"): item for item in items}
    if not by_id:
        return
    with connection.cursor() as cur:
        cur.execute("""
            SELECT i.content_id, a.username, a.display_name, i.duration_ms,
                (SELECT c.content_id FROM mobster_profile_avatar av JOIN content_item c
                 ON c.content_id=av.asset_id AND c.creator_account_id=av.account_id
                 WHERE av.account_id=a.account_id AND """ + AVATAR_GATE + """),
                ARRAY(SELECT ARRAY[c.content_id::text,c.media_type] FROM
                     unnest(array_prepend(p.attachment_content_id,p.extra_image_ids))
                     WITH ORDINALITY AS entry(id,idx) JOIN content_item c ON c.content_id=entry.id
                     WHERE c.creator_account_id=a.account_id ORDER BY entry.idx),
                """ + public_post_like_count_sql("i.content_id") + """,
                ARRAY(SELECT f.feedback_type FROM feed_item_feedback f WHERE f.content_id=i.content_id
                    AND f.account_id=%s AND f.is_active),
                p.visibility, """ + public_comment_count_sql("i.content_id") + """,
                """ + owner_pending_comment_count_sql("i.content_id") + """, i.is_short, i.media_type
            FROM content_item i JOIN fluxhub_account a ON a.account_id=i.creator_account_id
            LEFT JOIN social_post p ON p.post_id=i.content_id WHERE i.content_id=ANY(%s::uuid[])
        """, (account_id, account_id, account_id,
               account_id, account_id, account_id, account_id,
               account_id, account_id, account_id, account_id, account_id, list(by_id)))
        for cid, username, name, duration, avatar, extra, likes, flags, visibility, comments, pending, is_short, kind in cur.fetchall():
            item = by_id[str(cid)]
            # Fetch IDs and kinds in one ordered projection, including the cover.
            item.update(username="" if username.startswith("m_") else username,
                        displayName=name or ("Mobster member" if username.startswith("m_") else username),
                        avatarAssetId=str(avatar) if avatar else None, durationMs=duration, isShort=kind == "video" and bool(is_short) and len(extra) <= 1,
                        attachmentContentIds=[entry[0] for entry in extra],
                        attachmentMediaTypes=[entry[1] for entry in extra],
                        likeCount=likes, commentCount=int(comments), pendingCommentCount=int(pending), liked="like" in flags, disliked="dislike" in flags,
                        notInterested="not_interested" in flags, visibility=visibility or item.get("visibility", "public"))


def shared_post(connection, account_id, content_id):
    """Resolve an opaque share ID under the viewer's current access rules."""
    from .comment_service import _eligible
    cid = str(uuid.UUID(str(content_id)))
    with connection.cursor() as cur:
        author = _eligible(cur, account_id, cid)
        cur.execute("""SELECT i.source_type, i.media_type, i.title, i.body_text,
                              i.published_at, p.attachment_content_id
                       FROM content_item i LEFT JOIN social_post p ON p.post_id=i.content_id
                       WHERE i.content_id=%s""", (cid,))
        source, kind, title, body, published, first = cur.fetchone()
    item = dict(contentId=cid, sourceType=source, mediaType=kind, creatorId=author,
                title=title, body=body or "", publishedAt=published.isoformat(),
                postId=cid if source == "social_post" else None,
                attachmentContentId=str(first) if first else None)
    annotate_posts(connection, account_id, [item])
    return item


def edit_caption(connection, account_id, payload):
    if set(payload) != {"postId", "body"} or not isinstance(payload["body"], str):
        raise ValueError("post ID and caption required")
    post, owner = str(uuid.UUID(str(payload["postId"]))), str(uuid.UUID(str(account_id)))
    body = payload["body"].strip()
    if len(body) > 10000:
        raise ValueError("caption too long")
    with connection.cursor() as cur:
        cur.execute("""UPDATE social_post sp SET body_text=%s,updated_at=now()
            WHERE sp.post_id=%s AND sp.creator_account_id=%s AND sp.publication_state='published'
              AND sp.post_type IN ('image','video','audio') AND EXISTS (
                 SELECT 1 FROM content_item i WHERE i.content_id=sp.post_id
                 AND i.creator_account_id=sp.creator_account_id AND i.publication_state='published'
                 AND i.moderation_state='approved' AND i.deleted_at IS NULL)
            RETURNING post_type""", (body, post, owner))
        row = cur.fetchone()
        if not row:
            raise ValueError("post unavailable")
        cur.execute("""UPDATE content_item SET body_text=%s,title=%s,updated_at=now()
            WHERE content_id=%s AND creator_account_id=%s AND publication_state='published'
              AND moderation_state='approved' AND deleted_at IS NULL""",
            (body, body[:300] or row[0].capitalize()+" post", post, owner))
        if cur.rowcount != 1:
            raise ValueError("post unavailable")
    return {"postId": post, "body": body}
