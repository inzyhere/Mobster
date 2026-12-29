"""Native hashtag lookup and mention preferences. Never fetch user links."""
from datetime import datetime
import unicodedata

from .relationship_service import _id
from .community_service import PUBLIC_POST_VISIBILITY, native_catalogue_filter, annotate_posts
from .creator_assets import ASSET_GATE

TAGS = "mobster_social_hashtags(coalesce(c.title,'') || ' ' || coalesce(c.body_text,''))"
# Both branches preserve the existing publication, ownership, carousel and
# moderation gates. Explicit audience check is required even under FORCE RLS:
# a topic query must never expose private accounts to an unauthorized viewer.
GATE = """c.deleted_at IS NULL AND c.publication_state='published'
 AND c.moderation_state='approved' AND c.visibility='public'
 AND c.source_type IN ('social_post','catalogue_asset')
 AND c.post_job IS NULL AND c.published_at IS NOT NULL AND a.account_status='active'
 AND mobster_audience(%s,c.creator_account_id,'signed_in')
 AND ((c.source_type='social_post' AND sp.publication_state='published'
       AND sp.creator_account_id=c.creator_account_id
       AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids)
       AND """ + PUBLIC_POST_VISIBILITY.replace("ci.", "c.") + """)
      OR (""" + ASSET_GATE + """
          AND NOT EXISTS(SELECT 1 FROM mobster_profile_avatar av WHERE av.asset_id=c.content_id)
          """ + native_catalogue_filter + """))"""
FROM = """ FROM content_item c JOIN fluxhub_account a ON a.account_id=c.creator_account_id
 LEFT JOIN social_post sp ON sp.post_id=c.content_id WHERE """


def normalize_tag(raw):
    if not isinstance(raw, str) or len(raw) > 256:
        raise ValueError("invalid hashtag")
    tag = unicodedata.normalize("NFKC", raw).removeprefix("#").lower()
    if not 1 <= len(tag) <= 64 or not any(ch.isalnum() for ch in tag):
        raise ValueError("invalid hashtag")
    if any(not (ch == "_" or ch.isalnum() or unicodedata.category(ch).startswith("M")) for ch in tag):
        raise ValueError("invalid hashtag")
    return tag


def tagged_content(connection, viewer, raw_tag, *, limit=20, cursor=None):
    owner = _id(viewer)
    tag = normalize_tag(raw_tag)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("invalid limit")
    params = [owner,owner,owner,owner,tag]
    boundary = ""
    if cursor is not None:
        try:
            stamp, ident = cursor.split("|",1)
            stamp = datetime.fromisoformat(stamp)
            if stamp.tzinfo is None:
                raise ValueError()
            params += [stamp,_id(ident)]
            boundary = " AND (c.published_at,c.content_id)<(%s,%s)"
        except (ValueError, TypeError, AttributeError, OverflowError):
            raise ValueError("invalid hashtag cursor") from None
    with connection.cursor() as cur:
        cur.execute("""SELECT c.content_id,c.creator_account_id,c.source_type,c.media_type,
           c.title,c.body_text,c.published_at,sp.attachment_content_id,
           EXISTS(SELECT 1 FROM account_follow f WHERE f.follower_account_id=%s AND f.followed_account_id=c.creator_account_id)
           """+FROM+GATE+" AND "+TAGS+" @> ARRAY[%s]::text[]"+boundary+
            " ORDER BY c.published_at DESC,c.content_id DESC LIMIT %s",params+[limit+1])
        rows = cur.fetchall()
    items=[]
    for cid,creator,source,kind,title,body,stamp,attachment,following in rows[:limit]:
        # postId is a UI identity shared by the existing community screen; for
        # catalogue assets NativePost resolves assetId/contentId first.
        item=dict(postId=str(cid),contentId=str(cid),creatorId=str(creator),authorId=str(creator),
                  sourceType=source,mediaType=kind,postType=kind,title=title or "",body=body or "",
                  createdAt=stamp.isoformat(),publishedAt=stamp.isoformat(),visibility="public",
                  publicationState="published",moderationState="approved",
                  attachmentContentId=str(attachment) if attachment else None,following=bool(following))
        items.append(item)
    annotate_posts(connection, owner, items)
    return {"items":items,"nextCursor":rows[limit-1][6].isoformat()+"|"+str(rows[limit-1][0]) if len(rows)>limit else None}


def hashtag_suggestions(connection, viewer, raw_prefix):
    owner = _id(viewer)
    prefix = normalize_tag(raw_prefix)
    if len(prefix) < 2:
        return {"items":[]}
    # A bounded recent eligible sample, NOT a global trend count or an
    # unbounded ranking scan. The typed tag is always a valid new tag.
    with connection.cursor() as cur:
        cur.execute("""WITH recent AS (SELECT """+TAGS+" AS tags "+FROM+GATE+
          """ ORDER BY c.published_at DESC,c.content_id DESC LIMIT 200)
          SELECT tag FROM recent CROSS JOIN LATERAL unnest(tags) AS tag
          WHERE left(tag,length(%s))=%s GROUP BY tag ORDER BY count(*) DESC,tag COLLATE "C" LIMIT 10""",
                    (owner,owner,owner,prefix,prefix))
        rows=cur.fetchall()
    return {"items":[{"tag":row[0]} for row in rows]}


def mention_policy(connection, viewer, payload=None):
    owner = _id(viewer)
    with connection.cursor() as cur:
        if payload is not None:
            if not isinstance(payload,dict) or set(payload)!={"policy"} or payload["policy"] not in ("everyone","following","none"):
                raise ValueError("invalid mention policy")
            cur.execute("""INSERT INTO mobster_account_privacy(account_id,mention_policy)
                 VALUES(%s,%s) ON CONFLICT(account_id) DO UPDATE SET mention_policy=excluded.mention_policy,
                 updated_at=now()""",(owner,payload["policy"]))
            cur.execute("SELECT mobster_realtime_emit(%s,'notifications')",(owner,))
        cur.execute("SELECT mention_policy FROM mobster_account_privacy WHERE account_id=%s",(owner,))
        row=cur.fetchone()
    return {"policy":row[0] if row else "everyone"}
