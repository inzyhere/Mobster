"""Native comments: explicit moderation before public visibility."""
from __future__ import annotations
from datetime import datetime
import json
from .notification_service import _id
from .creator_assets import ASSET_GATE, AVATAR_GATE
from .feed_repository import ModeratorAccessDenied
from .comment_gifs import delivery_kind, expression_media_enabled, active_provider, direct_klipy_enabled, lookup, reference, valid_ref, validate_delivery


def _eligible(cur, owner, post):
    cur.execute("""SELECT ci.creator_account_id FROM content_item ci
        LEFT JOIN social_post sp ON ci.content_id = sp.post_id
        JOIN fluxhub_account a ON a.account_id = ci.creator_account_id
        WHERE ci.content_id = %s AND ci.post_job IS NULL
          AND mobster_gallery_ready(sp.creator_account_id,sp.extra_image_ids) AND (
          (ci.source_type='catalogue_asset' AND ci.media_type IN ('image','video','audio')
           AND ci.rights_state='cleared') OR
          (ci.source_type='social_post' AND sp.post_type IN ('text','image','video','audio')
                         AND (sp.post_type = 'text' OR (ci.rights_state = 'cleared' AND EXISTS (
                             SELECT 1 FROM content_item asset WHERE asset.content_id = sp.attachment_content_id
                               AND asset.creator_account_id = sp.creator_account_id
                               AND asset.media_type = sp.post_type
                               AND asset.source_type = 'catalogue_asset'
                               AND asset.visibility = 'public' AND asset.publication_state = 'published'
                               AND asset.rights_state = 'cleared' AND asset.moderation_state = 'approved'
                               AND asset.safety_state IN ('clean','unscanned') AND asset.availability_state = 'available'
                               AND asset.deleted_at IS NULL)))
          AND sp.publication_state = 'published' AND sp.visibility = 'public'))
          AND ci.publication_state = 'published' AND ci.visibility = 'public'
          AND ci.moderation_state = 'approved' AND ci.rights_state IN ('pending','cleared')
          AND ci.safety_state IN ('clean','unscanned') AND ci.availability_state = 'available'
          AND ci.deleted_at IS NULL AND a.account_status = 'active'
          AND NOT EXISTS (SELECT 1 FROM account_block b
            WHERE (b.blocker_account_id = %s AND b.blocked_account_id = a.account_id)
               OR (b.blocker_account_id = a.account_id AND b.blocked_account_id = %s))
        FOR SHARE OF ci, a""", (post, owner, owner))
    row = cur.fetchone()
    if row is None:
        cur.execute("""SELECT 1 FROM mobster_discussion_target t
            JOIN fluxhub_account a ON a.account_id=%s AND a.account_status='active'
            WHERE t.target_id=%s AND t.external_key IS NOT NULL FOR SHARE OF t,a""", (owner,post))
        if cur.fetchone() is None:
            raise ValueError("post unavailable")
        # External discussions have no Mobster content owner to notify.
        return None
    return str(row[0])


# Use existing authorized, verified media; never accept arbitrary remote URLs.
_ATTACHMENT_GATE = """c.media_type='image' AND c.mime_type IN
    ('image/jpeg','image/png','image/webp','image/gif')
    AND (EXISTS (SELECT 1 FROM fluxhub_upload_session u
        WHERE u.content_id=c.content_id AND u.creator_account_id=c.creator_account_id
          AND u.state='verified' AND u.actual_size_bytes BETWEEN 1 AND 5242880)
      OR EXISTS (SELECT 1 FROM mobster_creator_upload_publication p
        JOIN mobster_creator_multipart_session s ON s.upload_id=p.upload_id
        JOIN mobster_creator_cloud_connection k ON k.connection_id=s.connection_id
          AND k.owner_account_id=s.owner_account_id AND k.provider=s.provider
          AND k.provider_subject=s.provider_subject
        JOIN fluxhub_content_storage_location l ON l.storage_location_id=p.storage_location_id
          AND l.content_id=p.content_id AND l.owner_account_id=s.owner_account_id
          AND l.provider_key=s.provider AND l.provider_object_ref='creator-upload:' || s.upload_id::text
          AND l.content_sha256=p.media_sha256 AND l.size_bytes=s.size_bytes AND l.mime_type=c.mime_type
        WHERE p.content_id=c.content_id AND s.owner_account_id=c.creator_account_id
          AND p.state='published' AND s.state='completed' AND k.state='authorized'
          AND s.provider IN ('backblaze_b2','terabox')
          AND p.version_id=s.completed_version_id AND s.size_bytes BETWEEN 1 AND 5242880
          AND l.state='healthy' AND l.verified_at IS NOT NULL AND l.deletion_status='not_requested'
          AND (l.retention_until IS NULL OR l.retention_until>now())))"""


def _check_attachment(cur, owner, asset):
    cur.execute("""SELECT c.mime_type FROM content_item c
        WHERE c.content_id=%s AND c.creator_account_id=%s AND """
        + ASSET_GATE + " AND " + _ATTACHMENT_GATE + " FOR SHARE OF c", (asset, owner))
    row = cur.fetchone()
    if not row:
        raise ValueError("comment attachment unavailable")
    return row[0]


def _annotate_attachments(cur, items):
    ids = [item["commentId"] for item in items]
    if not ids:
        return
    # Both attachment types are mutually exclusive by the comment constraint.
    # Read the bounded page in a single snapshot; retain both verification gates.
    cur.execute("""SELECT m.comment_id,c.content_id,c.mime_type,false AS gallery
        FROM mobster_post_comment m
        JOIN content_item c ON c.content_id=m.attachment_content_id AND c.creator_account_id=m.author_id
        WHERE m.comment_id=ANY(%s::uuid[]) AND """ + ASSET_GATE + " AND " + _ATTACHMENT_GATE + """
        UNION ALL
        SELECT c.comment_id,m.media_id,m.mime_type,true AS gallery
        FROM mobster_post_comment c
        JOIN mobster_comment_media m ON m.media_id=c.gallery_attachment_id
          AND m.author_id=c.author_id AND m.post_id=c.post_id
        WHERE c.comment_id=ANY(%s::uuid[]) AND m.object_version IS NOT NULL""", (ids, ids))
    found = {}
    for comment_id, asset_id, mime, gallery in cur.fetchall():
        attachment = {"assetId": str(asset_id), "mimeType": mime}
        if gallery:
            attachment["source"] = "comment_gallery"
        found[str(comment_id)] = attachment
    for item in items:
        item["attachment"] = found.get(item["commentId"])


def _limit(limit):
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")


def _item(row):
    return {"commentId": str(row[0]), "authorId": str(row[1]),
            "authorName": row[2] or ("Mobster member" if row[3].startswith("m_") else row[3]),
            "username": "" if row[3].startswith("m_") else row[3],
            "avatarAssetId": str(row[8]) if row[8] else None,
            "parentId": row[7], "body": row[4], "state": row[5], "createdAt": row[6].isoformat(),
            "gif": reference(row[9], row[10], row[11] if len(row)>11 else None)}


def _check_parent(cur, post, owner, parent):
    cur.execute("""SELECT c.comment_id FROM mobster_post_comment c
        JOIN fluxhub_account a ON a.account_id=c.author_id
        WHERE c.comment_id=%s AND c.post_id=%s AND c.parent_id IS NULL
          AND c.state='approved' AND a.account_status='active'
          AND NOT EXISTS (SELECT 1 FROM account_block b
              WHERE (b.blocker_account_id=%s AND b.blocked_account_id=c.author_id)
                 OR (b.blocked_account_id=%s AND b.blocker_account_id=c.author_id))
        FOR SHARE OF c,a""", (parent, post, owner, owner))
    if not cur.fetchone():
        raise ValueError("parent unavailable")


def _check_reply_target(cur, post, owner, parent, target):
    """Validate an addressed reply without adding another nesting level.

    The root parent stays the persisted thread identity; the addressed user's
    mention is part of the body. Neither a blocked/removed child nor a child
    in another thread/post is a valid target.
    """
    if target is None:
        return
    if parent is None or target == parent:
        raise ValueError("reply target unavailable")
    cur.execute("""SELECT c.comment_id FROM mobster_post_comment c
        JOIN fluxhub_account a ON a.account_id=c.author_id
        WHERE c.comment_id=%s AND c.post_id=%s AND c.parent_id=%s
          AND c.state='approved' AND a.account_status='active'
          AND NOT EXISTS (SELECT 1 FROM account_block b
            WHERE (b.blocker_account_id=%s AND b.blocked_account_id=c.author_id)
               OR (b.blocked_account_id=%s AND b.blocker_account_id=c.author_id))
        FOR SHARE OF c,a""", (target, post, parent, owner, owner))
    if not cur.fetchone():
        raise ValueError("reply target unavailable")


def _annotate_likes(cur, owner, items):
    for item in items:
        item.update(liked=False, likeCount=0)
    approved = [item["commentId"] for item in items if item["state"] == "approved"]
    if not approved:
        return
    cur.execute("""SELECT l.comment_id, count(*), bool_or(l.account_id=%s::uuid)
        FROM mobster_comment_like l
        JOIN fluxhub_account a ON a.account_id=l.account_id AND a.account_status='active'
        WHERE l.comment_id=ANY(%s::uuid[])
          AND NOT EXISTS (SELECT 1 FROM account_block b
              WHERE (b.blocker_account_id=%s AND b.blocked_account_id=l.account_id)
                 OR (b.blocked_account_id=%s AND b.blocker_account_id=l.account_id))
        GROUP BY l.comment_id""", (owner, approved, owner, owner))
    counts = {str(row[0]): (int(row[1]), bool(row[2])) for row in cur.fetchall()}
    for item in items:
        item["likeCount"], item["liked"] = counts.get(item["commentId"], (0, False))


def _change_like(connection, owner, payload):
    if set(payload) != {"action", "postId", "commentId", "liked"} or type(payload["liked"]) is not bool:
        raise ValueError("invalid comment reaction")
    post, identifier = _id(payload["postId"]), _id(payload["commentId"])
    liked = payload["liked"]
    with connection.cursor() as cur:
        _eligible(cur, owner, post)
        cur.execute("""SELECT c.parent_id FROM mobster_post_comment c
            JOIN fluxhub_account a ON a.account_id=c.author_id
            WHERE c.comment_id=%s AND c.post_id=%s AND c.state='approved'
              AND a.account_status='active'
              AND NOT EXISTS (SELECT 1 FROM account_block b
                  WHERE (b.blocker_account_id=%s AND b.blocked_account_id=c.author_id)
                     OR (b.blocked_account_id=%s AND b.blocker_account_id=c.author_id))
            FOR SHARE OF c,a""", (identifier, post, owner, owner))
        row = cur.fetchone()
        if row is None:
            raise ValueError("comment unavailable")
        if row[0] is not None:
            _check_parent(cur, post, owner, str(row[0]))
        if liked:
            cur.execute("""INSERT INTO mobster_comment_like(comment_id, account_id)
                VALUES (%s,%s) ON CONFLICT DO NOTHING""", (identifier, owner))
        else:
            cur.execute("DELETE FROM mobster_comment_like WHERE comment_id=%s AND account_id=%s",
                        (identifier, owner))
        result = {"commentId": identifier, "state": "approved"}
        _annotate_likes(cur, owner, [result])
    return result


# Only public, viewer-visible comments count; an approved reply is counted only
# while its approved root is also accessible. Reused by feed, sheet and realtime.
def public_comment_count_sql(target):
    return """(SELECT count(*) FROM mobster_post_comment m
        JOIN fluxhub_account v ON v.account_id=m.author_id AND v.account_status='active'
        WHERE m.post_id=""" + target + """ AND m.state='approved'
          AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
            (b.blocker_account_id=%s AND b.blocked_account_id=m.author_id)
            OR (b.blocked_account_id=%s AND b.blocker_account_id=m.author_id))
          AND (m.parent_id IS NULL OR EXISTS (
            SELECT 1 FROM mobster_post_comment r
            JOIN fluxhub_account a ON a.account_id=r.author_id AND a.account_status='active'
            WHERE r.comment_id=m.parent_id AND r.post_id=m.post_id
              AND r.parent_id IS NULL AND r.state='approved'
              AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
                (b.blocker_account_id=%s AND b.blocked_account_id=r.author_id)
                OR (b.blocked_account_id=%s AND b.blocker_account_id=r.author_id)))))"""


def owner_pending_comment_count_sql(target):
    # Same visibility and approved-root gates as the public aggregate, but
    # restrict pending submissions to this authenticated author only.
    return public_comment_count_sql(target).replace(
        "m.state='approved'", "(m.state='pending' AND m.author_id=%s)", 1)


def discussion_comment_counts(cur, owner, post):
    cur.execute("SELECT " + public_comment_count_sql("%s") + ", " +
                owner_pending_comment_count_sql("%s"),
                (post, owner, owner, owner, owner,
                 post, owner, owner, owner, owner, owner))
    approved, pending = cur.fetchone()
    return {"commentCount": int(approved), "pendingCommentCount": int(pending)}


def public_comment_count(cur, owner, post):
    cur.execute("SELECT " + public_comment_count_sql("%s"), (post, owner, owner, owner, owner))
    return int(cur.fetchone()[0])


def list_comments(connection, account_id, post_id, *, limit=20, cursor=None, parent_id=None, comment_id=None):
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
        if parent_id is not None:
            parent_id = _id(parent_id)
            _check_parent(cur, post, owner, parent_id)
            boundary += " AND c.parent_id=%s"
            params.append(parent_id)
        else:
            boundary += " AND c.parent_id IS NULL"
        if comment_id is not None:
            boundary += " AND c.comment_id=%s"
            params.append(_id(comment_id))
        cur.execute("""SELECT c.comment_id, c.author_id, a.display_name, a.username,
                c.body, c.state, c.created_at, c.parent_id::text,
                (SELECT c.content_id FROM mobster_profile_avatar av JOIN content_item c
                 ON c.content_id=av.asset_id AND c.creator_account_id=av.account_id
                 WHERE av.account_id=a.account_id AND """ + AVATAR_GATE + """),
                c.external_gif_provider, c.external_gif_key, c.external_gif_delivery
                FROM mobster_post_comment c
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
        items = [_item(row) for row in rows[:limit]]
        _annotate_likes(cur, owner, items)
        _annotate_attachments(cur, items)
        if items and parent_id is None:
            cur.execute("""SELECT r.parent_id, count(*), count(*) FILTER (WHERE r.state='pending')
                FROM mobster_post_comment r
                JOIN fluxhub_account a ON a.account_id=r.author_id
                WHERE r.parent_id=ANY(%s::uuid[]) AND r.post_id=%s AND a.account_status='active'
                  AND (r.state='approved' OR (r.state='pending' AND r.author_id=%s))
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=%s AND b.blocked_account_id=r.author_id)
                       OR (b.blocked_account_id=%s AND b.blocker_account_id=r.author_id))
                GROUP BY r.parent_id""", ([i["commentId"] for i in items], post, owner, owner, owner))
            counts = {str(key): (int(count), int(pending)) for key, count, pending in cur.fetchall()}
            for item in items:
                count, pending = counts.get(item["commentId"], (0, 0))
                item["replyCount"], item["pendingReplyCount"] = count, pending
        counts = discussion_comment_counts(cur, owner, post)
        thread_count = None
        thread_pending = None
        if parent_id is not None:
            cur.execute("""SELECT count(*), count(*) FILTER (WHERE r.state='pending')
                FROM mobster_post_comment r
                JOIN fluxhub_account a ON a.account_id=r.author_id AND a.account_status='active'
                WHERE r.parent_id=%s AND r.post_id=%s
                  AND (r.state='approved' OR (r.state='pending' AND r.author_id=%s))
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=%s AND b.blocked_account_id=r.author_id)
                       OR (b.blocked_account_id=%s AND b.blocker_account_id=r.author_id))""",
                (parent_id, post, owner, owner, owner))
            thread_count, thread_pending = map(int, cur.fetchone())
    return {"items": items, **counts,
            **({"replyCount": thread_count, "pendingReplyCount": thread_pending}
               if thread_count is not None else {}),
            "nextCursor": rows[limit-1][6].isoformat() + "|" + str(rows[limit-1][0])
            if len(rows) > limit else None}


def focused_comment(connection, account_id, post_id, comment_id):
    owner, post, identifier = _id(account_id), _id(post_id), _id(comment_id)
    with connection.cursor() as cur:
        _eligible(cur, owner, post)
        cur.execute("""SELECT parent_id FROM mobster_post_comment
            WHERE post_id=%s AND comment_id=%s AND state='approved'""", (post, identifier))
        row = cur.fetchone()
    if row is None:
        return {"root": None, "reply": None}
    root_id = str(row[0]) if row[0] else identifier
    root = list_comments(connection, owner, post, comment_id=root_id, limit=1)["items"]
    if not root or root[0]["state"] != "approved":
        return {"root": None, "reply": None}
    reply = []
    if row[0]:
        reply = list_comments(connection, owner, post, parent_id=root_id, comment_id=identifier, limit=1)["items"]
        if not reply or reply[0]["state"] != "approved":
            return {"root": None, "reply": None}
    return {"root": root[0], "reply": reply[0] if reply else None}


def recent_comment_gifs(connection, account_id, provider):
    """Derive recent IDs from this member's own submitted comments; no history table."""
    owner = _id(account_id)
    with connection.cursor() as cur:
        cur.execute("""SELECT external_gif_key,external_gif_delivery FROM (
            SELECT external_gif_key,external_gif_delivery, created_at, comment_id
            FROM mobster_post_comment
            WHERE author_id=%s AND external_gif_provider=%s AND external_gif_key IS NOT NULL
              AND state IN ('approved','pending')
            ORDER BY created_at DESC, comment_id DESC LIMIT 80
        ) AS recent ORDER BY created_at DESC, comment_id DESC""", (owner, provider))
        recent = {}
        for row in cur.fetchall():
            key, delivery = row[0], row[1] if len(row)>1 else None
            identity = (key, delivery_kind(delivery))
            if identity not in recent:
                recent[identity] = delivery
            elif recent[identity] is None and delivery is not None:
                recent[identity] = delivery
        return {"items": [reference(provider, key, delivery)
                          for (key, _), delivery in list(recent.items())[:12]]}


def _lock_submission(cur, identifier):
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("mobster:comment-media:" + identifier,))


def change_comment(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload, dict):
        raise ValueError("comment action required")
    action = payload.get("action")
    if action == "like":
        return _change_like(connection, owner, payload)
    if action == "remove" and set(payload) == {"action","commentId"}:
        identifier = _id(payload["commentId"])
        with connection.cursor() as cur:
            cur.execute("""UPDATE mobster_post_comment SET state = 'removed', body = '', attachment_content_id=NULL, gallery_attachment_id=NULL,
                           external_gif_provider=NULL, external_gif_key=NULL, external_gif_delivery=NULL
                           WHERE author_id = %s AND comment_id = %s
                           RETURNING comment_id""", (owner, identifier))
            if cur.fetchone() is None:
                raise ValueError("comment unavailable")
        return {"accepted": True}
    if action != "create" or set(payload) - {"parentId", "attachmentId", "gif", "replyToId"} != {"action","postId","commentId","body"}:
        raise ValueError("invalid comment action")
    post, identifier = _id(payload["postId"]), _id(payload["commentId"])
    body = payload["body"]
    if not isinstance(body, str) or len(body.strip()) > 2000 or "\0" in body:
        raise ValueError("comment must contain at most 2000 characters")
    body = body.strip()
    attachment = _id(payload["attachmentId"]) if "attachmentId" in payload else None
    provider = gif_key = delivery = None
    if "gif" in payload:
        gif = payload["gif"]
        if not isinstance(gif, dict) or set(gif) - {"delivery"} != {"provider", "id"}:
            raise ValueError("invalid GIF reference")
        provider, gif_key = gif["provider"], gif["id"]
        if attachment or not isinstance(provider, str) or not valid_ref(provider, gif_key):
            raise ValueError("invalid GIF reference")
        if "delivery" in gif:
            projected = validate_delivery(provider, gif["delivery"])
            if delivery_kind(projected) != "gif" and not expression_media_enabled(owner):
                raise ValueError("Expressive media kind is not available")
            delivery = json.dumps(projected, ensure_ascii=False, separators=(",", ":"))
    if not body and not attachment and not gif_key:
        raise ValueError("comment requires text or an attachment")
    parent = _id(payload["parentId"]) if "parentId" in payload else None
    target = _id(payload["replyToId"]) if "replyToId" in payload else None
    if target is not None and parent is None:
        raise ValueError("reply target requires a parent")
    with connection.cursor() as cur:
        _lock_submission(cur, identifier)
        _eligible(cur, owner, post)
        cur.execute("SELECT 1 FROM mobster_comment_media WHERE media_id=%s", (identifier,))
        if cur.fetchone():
            raise ValueError("comment submission unavailable")
        if attachment:
            _check_attachment(cur, owner, attachment)
        if parent:
            _check_parent(cur, post, owner, parent)
        _check_reply_target(cur, post, owner, parent, target)
        if gif_key:
            # Idempotent retries must not use a new provider request or attach a different GIF.
            cur.execute("""SELECT state FROM mobster_post_comment
                WHERE comment_id=%s AND author_id=%s AND post_id=%s AND body=%s
                AND parent_id IS NOT DISTINCT FROM %s::uuid
                AND reply_to_id IS NOT DISTINCT FROM %s::uuid
                AND external_gif_provider=%s AND external_gif_key=%s
                AND external_gif_delivery IS NOT DISTINCT FROM %s::jsonb""",
                (identifier, owner, post, body, parent, target, provider, gif_key, delivery))
            existing = cur.fetchone()
            if existing:
                return {"commentId": identifier, "state": existing[0]}
            if provider == "klipy":
                # Untrusted client supplies a bounded provider reference. It stays
                # pending until an independent moderator inspects the exact delivery.
                if active_provider(owner) != "klipy" or not direct_klipy_enabled(owner):
                    raise ValueError("GIF source is not available")
            elif lookup(provider, gif_key) is None:
                raise ValueError("GIF is no longer available")
        cur.execute("""INSERT INTO mobster_post_comment (comment_id, post_id, author_id,
                       body, parent_id, reply_to_id, attachment_content_id, external_gif_provider, external_gif_key, external_gif_delivery, state)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s) ON CONFLICT DO NOTHING""",
                    (identifier, post, owner, body, parent, target, attachment, provider, gif_key, delivery,
                     'pending' if provider == 'klipy' else 'approved'))
        cur.execute("""SELECT state FROM mobster_post_comment c
                       WHERE comment_id = %s AND author_id = %s AND post_id = %s AND body = %s
                       AND (c.parent_id::text) IS NOT DISTINCT FROM %s::text
                       AND c.reply_to_id IS NOT DISTINCT FROM %s::uuid
                       AND c.attachment_content_id IS NOT DISTINCT FROM %s::uuid
                       AND c.gallery_attachment_id IS NULL
                       AND c.external_gif_provider IS NOT DISTINCT FROM %s::text
                       AND c.external_gif_key IS NOT DISTINCT FROM %s::text
                       AND c.external_gif_delivery IS NOT DISTINCT FROM %s::jsonb""",
                    (identifier, owner, post, body, parent, target, attachment, provider, gif_key, delivery))
        row = cur.fetchone()
        if not row:
            raise ValueError("comment submission unavailable")
    return {"commentId": identifier, "state": row[0]}


def _moderator(cur, reviewer):
    cur.execute("""SELECT 1 FROM fluxhub_moderator WHERE account_id = %s
                   AND active = TRUE AND can_review_content = TRUE FOR SHARE""", (reviewer,))
    if not cur.fetchone():
        raise ModeratorAccessDenied("content moderation permission required")


def moderation_queue(connection, account_id, *, limit=25):
    reviewer = _id(account_id)
    _limit(limit)
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT comment_id, post_id, author_id, body, created_at, attachment_content_id,
                              gallery_attachment_id, external_gif_provider, external_gif_key, external_gif_delivery
                       FROM mobster_post_comment WHERE state = 'pending' AND author_id <> %s
                       ORDER BY created_at, comment_id LIMIT %s""", (reviewer, limit))
        rows = cur.fetchall()
    return {"items": [{"commentId": str(r[0]), "postId": str(r[1]), "authorId": str(r[2]),
                       "body": r[3], "createdAt": r[4].isoformat(),
                       "attachmentId": str(r[5] or r[6]) if r[5] or r[6] else None,
                       "attachmentSource": "comment_gallery" if r[6] else "catalogue",
                       "gif": reference(r[7], r[8], r[9] if len(r)>9 else None)} for r in rows]}


def review_comment(connection, account_id, payload, *, storage=None):
    reviewer = _id(account_id)
    if not isinstance(payload, dict) or set(payload) - {"reviewedGif"} != {"commentId","decision"}:
        raise ValueError("commentId and decision required")
    identifier = _id(payload["commentId"])
    decision = payload["decision"]
    if decision not in ("approved","removed"):
        raise ValueError("invalid moderation decision")
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT post_id, author_id, state, attachment_content_id, gallery_attachment_id, parent_id,
                              external_gif_provider, external_gif_key, external_gif_delivery FROM mobster_post_comment
                       WHERE comment_id = %s FOR UPDATE""", (identifier,))
        row = cur.fetchone()
        if not row or row[2] != "pending":
            raise ValueError("comment is not awaiting review")
        post, author = str(row[0]), str(row[1])
        if author == reviewer:
            raise ModeratorAccessDenied("cannot review your own comment")
        recipient = _eligible(cur, author, post) if decision == "approved" else None
        if decision == "approved":
            cur.execute("SELECT 1 FROM fluxhub_account WHERE account_id=%s AND account_status='active' FOR SHARE", (author,))
            if not cur.fetchone():
                raise ValueError("comment author unavailable")
            if row[5]:
                _check_parent(cur, post, author, str(row[5]))
        if decision == "approved" and row[6] == "klipy":
            # The server does not claim independent provider validation. Only
            # an authorized, distinct reviewer can attest to the exact stored
            # reference, after resolving it on their client and inspecting it.
            if not direct_klipy_enabled() or payload.get("reviewedGif") != reference(row[6], row[7], row[8] if len(row)>8 else None):
                raise ValueError("GIF requires independent client inspection")
        elif "reviewedGif" in payload:
            raise ValueError("invalid GIF review")
        elif decision == "approved" and row[7] and lookup(row[6], row[7]) is None:
            raise ValueError("GIF is no longer available")
        if decision == "approved" and row[3]:
            _check_attachment(cur, author, str(row[3]))
        if decision == "approved" and row[4]:
            cur.execute("""SELECT storage_key, normalized_sha256, object_version FROM mobster_comment_media WHERE media_id=%s
                AND author_id=%s AND post_id=%s AND object_version IS NOT NULL FOR SHARE""",
                (row[4],author,post))
            media = cur.fetchone()
            if not media:
                raise ValueError("comment attachment unavailable")
            from .upload_service import UploadStorageUnavailable
            try:
                if storage is None or storage.get_object_version(media[0], media[1]) != media[2]:
                    raise ValueError("comment attachment changed")
            except Exception as exc:
                raise UploadStorageUnavailable("comment attachment integrity unavailable") from exc
        cur.execute("""INSERT INTO mobster_comment_review (comment_id, reviewer_id, decision)
                       VALUES (%s, %s, %s)""", (identifier, reviewer, decision))
        cur.execute("""UPDATE mobster_post_comment SET state = %s,
                       body = CASE WHEN %s = 'removed' THEN '' ELSE body END,
                       attachment_content_id = CASE WHEN %s = 'removed' THEN NULL ELSE attachment_content_id END,
                       gallery_attachment_id = CASE WHEN %s = 'removed' THEN NULL ELSE gallery_attachment_id END,
                       external_gif_provider = CASE WHEN %s = 'removed' THEN NULL ELSE external_gif_provider END,
                       external_gif_key = CASE WHEN %s = 'removed' THEN NULL ELSE external_gif_key END,
                       external_gif_delivery = CASE WHEN %s = 'removed' THEN NULL ELSE external_gif_delivery END
                       WHERE comment_id = %s""",
                    (decision, decision, decision, decision, decision, decision, decision, identifier))
    # The approval trigger emits the exact authorized reply/comment/mention once.
    return {"commentId": identifier, "state": decision}
