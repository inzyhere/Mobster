"""One paginated profile library, preserving ownership and publication boundaries."""
from datetime import datetime
from .relationship_service import _id, _visible
from .community_service import PUBLIC_POST_VISIBILITY, annotate_posts, native_catalogue_filter
from .creator_assets import ASSET_GATE


PROFILE_TABS = frozenset(("posts", "reels", "images", "songs"))
# Keep this bound identical to Android's authoritative native short policy.
_SHORT_POST = """ci.media_type='video' AND ci.is_short
    AND COALESCE(ci.duration_ms,0)<=180000 AND cardinality(sp.extra_image_ids)=0"""
_SHORT_ASSET = "c.media_type='video' AND c.is_short AND COALESCE(c.duration_ms,0)<=180000"
_POST_FILTERS = {
    "posts": "TRUE",
    "reels": _SHORT_POST,
    "images": """(sp.post_type='image' OR EXISTS (
        SELECT 1 FROM content_item img WHERE img.content_id=ANY(sp.extra_image_ids)
          AND img.creator_account_id=sp.creator_account_id AND img.media_type='image'))""",
    "songs": "sp.post_type='audio'",
}
_ASSET_FILTERS = {
    "posts": "c.media_type='video' AND NOT (" + _SHORT_ASSET + ")",
    "reels": _SHORT_ASSET,
    "images": "c.media_type='image'",
    "songs": "c.media_type='audio'",
}


# Shared by the profile media pager and both account-header counts. Keep the
# actual public post and catalog gates in the query (never count draft/withdrawn
# or inaccessible children with a simplified approximation).
_PROFILE_POST_BASE = """sp.creator_account_id=%s AND sp.publication_state='published'
    AND a.account_status='active' AND ci.source_type='social_post'
    AND ci.creator_account_id=sp.creator_account_id
    AND ci.post_job IS NULL AND ci.deleted_at IS NULL
    AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)"""
_PROFILE_ASSET_GATE = """c.creator_account_id=%s AND a.account_status='active'
    AND NOT EXISTS (SELECT 1 FROM account_block b
        WHERE (b.blocker_account_id=%s AND b.blocked_account_id=c.creator_account_id)
           OR (b.blocked_account_id=%s AND b.blocker_account_id=c.creator_account_id))
    AND """ + ASSET_GATE + """
    AND NOT EXISTS (SELECT 1 FROM mobster_profile_avatar av
        WHERE av.account_id=c.creator_account_id AND av.asset_id=c.content_id)
    """ + native_catalogue_filter


PROFILE_PUBLIC_ENTRIES_SQL = """
    SELECT sp.post_id AS content_id
    FROM social_post sp JOIN content_item ci ON ci.content_id=sp.post_id
      JOIN fluxhub_account a ON a.account_id=sp.creator_account_id
    WHERE """ + _PROFILE_POST_BASE + " AND " + PUBLIC_POST_VISIBILITY + """
    UNION ALL
    SELECT c.content_id
    FROM content_item c JOIN fluxhub_account a ON a.account_id=c.creator_account_id
      LEFT JOIN social_post sp ON sp.post_id=c.content_id
    WHERE """ + _PROFILE_ASSET_GATE
PROFILE_PUBLIC_COUNT_SQL = "SELECT count(*) FROM (" + PROFILE_PUBLIC_ENTRIES_SQL + ") AS visible_profile_entries"


def profile_public_params(viewer, creator):
    return (creator, viewer, viewer, creator, viewer, viewer)


def list_profile_media(connection, account_id, creator_id, *, tab="posts", limit=20, cursor=None):
    owner, creator = _id(account_id), _id(creator_id)
    if tab not in PROFILE_TABS:
        raise ValueError("invalid profile tab")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    boundary, boundary_params = "", []
    if cursor is not None:
        try:
            stamp, identifier = cursor.split("|", 1)
            stamp = datetime.fromisoformat(stamp)
            if stamp.tzinfo is None:
                raise ValueError("invalid timestamp")
            boundary_params = [stamp, _id(identifier)]
            boundary = "WHERE (stamp,id) < (%s,%s)"
        except (ValueError, TypeError, AttributeError, OverflowError):
            raise ValueError("invalid profile cursor") from None

    # Same public visibility gate as community posts; only the author's own
    # authenticated view may include their published private/follower posts.
    own = owner == creator
    post_gate = "TRUE" if own else PUBLIC_POST_VISIBILITY
    post_params = [creator] + ([] if own else [owner, owner])
    with connection.cursor() as cur:
        _visible(cur, owner, creator)
        cur.execute("""
            WITH profile_entries AS (
              SELECT sp.post_id AS id, false AS asset, sp.created_at AS stamp,
                sp.post_type AS media_type, ci.title, sp.body_text AS body,
                sp.visibility, ci.publication_state, ci.moderation_state,
                sp.attachment_content_id AS attachment, ci.duration_ms, ci.is_short
              FROM social_post sp JOIN content_item ci ON ci.content_id=sp.post_id
                JOIN fluxhub_account a ON a.account_id=sp.creator_account_id
              WHERE """ + _PROFILE_POST_BASE + """
                AND (""" + post_gate + """)
                AND (""" + _POST_FILTERS[tab] + """)
              UNION ALL
              SELECT c.content_id,true,c.published_at,c.media_type,c.title,c.body_text,
                c.visibility,c.publication_state,c.moderation_state,NULL::uuid,
                c.duration_ms,c.is_short
              FROM content_item c JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                LEFT JOIN social_post sp ON sp.post_id=c.content_id
              WHERE """ + _PROFILE_ASSET_GATE + """
                AND (""" + _ASSET_FILTERS[tab] + """)
            )
            SELECT id,asset,stamp,media_type,title,body,visibility,publication_state,
              moderation_state,attachment,duration_ms,is_short FROM profile_entries
            """ + boundary + " ORDER BY stamp DESC,id DESC LIMIT %s",
            post_params + [creator, owner, owner] + boundary_params + [limit + 1])
        rows = cur.fetchall()

    items = []
    for cid, asset, stamp, kind, title, body, visibility, publication, moderation, attachment, duration, short in rows[:limit]:
        item = dict(title=title or "", body=body or "", visibility=visibility,
                    publicationState=publication, moderationState=moderation,
                    durationMs=int(duration or 0), isShort=kind == "video" and bool(short))
        if asset:
            item.update(assetId=str(cid), creatorId=creator, sourceType="catalogue_asset",
                        mediaType=kind, publishedAt=stamp.isoformat())
        else:
            item.update(postId=str(cid), authorId=creator, postType=kind,
                        createdAt=stamp.isoformat(), attachmentContentId=str(attachment) if attachment else None)
        items.append(item)
    annotate_posts(connection, owner, items)
    return {"items": items, "nextCursor": rows[limit-1][2].isoformat()+"|"+str(rows[limit-1][0])
            if len(rows)>limit else None}
