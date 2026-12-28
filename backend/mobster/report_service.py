"""Private reports and audited moderator decisions; reporting never auto-removes content."""
from __future__ import annotations
import uuid
from .notification_service import _id
from .comment_service import _eligible, _moderator
from .feed_repository import ModeratorAccessDenied

REASONS = ("spam","harassment","sexual_content","violence","rights","other")


def submit_report(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) not in (
        {"postId","reason"}, {"postId","commentId","reason"}):
        raise ValueError("postId and reason required")
    post = _id(payload["postId"])
    reason = payload["reason"]
    if reason not in REASONS:
        raise ValueError("invalid report reason")
    comment = _id(payload["commentId"]) if "commentId" in payload else None
    with connection.cursor() as cur:
        try:
            author = _eligible(cur, owner, post)
        except ValueError:
            if comment:
                raise
            cur.execute("""SELECT ci.creator_account_id FROM content_item ci
                JOIN fluxhub_account a ON a.account_id=ci.creator_account_id
                WHERE ci.content_id=%s AND ci.source_type='catalogue_asset'
                  AND ci.publication_state='published' AND ci.visibility='public'
                  AND ci.rights_state='cleared' AND ci.moderation_state='approved'
                  AND ci.safety_state IN ('clean','unscanned')
                  AND ci.availability_state='available' AND ci.deleted_at IS NULL
                  AND a.account_status='active'
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id=%s AND b.blocked_account_id=ci.creator_account_id)
                       OR (b.blocked_account_id=ci.creator_account_id AND b.blocker_account_id=%s))""",
                (post,owner,owner))
            row = cur.fetchone()
            if not row:
                raise ValueError("content unavailable")
            author = str(row[0])
        if not comment and author is None:
            raise ValueError("only Mobster comments can be reported on external videos")
        if comment:
            cur.execute("""SELECT c.author_id FROM mobster_post_comment c
                JOIN fluxhub_account a ON a.account_id = c.author_id
                WHERE c.comment_id = %s AND c.post_id = %s AND c.state = 'approved'
                  AND a.account_status = 'active'
                  AND NOT EXISTS (SELECT 1 FROM account_block b
                    WHERE (b.blocker_account_id = %s AND b.blocked_account_id = c.author_id)
                       OR (b.blocked_account_id = %s AND b.blocker_account_id = c.author_id))""",
                (comment,post,owner,owner))
            row = cur.fetchone()
            if not row:
                raise ValueError("comment unavailable")
            author = str(row[0])
        if author == owner:
            raise ValueError("cannot report your own content")
        cur.execute("""INSERT INTO mobster_content_report
            (report_id,reporter_id,post_id,comment_id,reason)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (str(uuid.uuid4()),owner,post,comment,reason))
    return {"accepted": True}


def withdraw_post(connection, account_id, payload):
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) not in ({"postId"},{"assetId"}):
        raise ValueError("postId or assetId required")
    if "assetId" in payload:
        asset = _id(payload["assetId"])
        with connection.cursor() as cur:
            cur.execute("""UPDATE content_item SET publication_state='removed',updated_at=now()
                WHERE content_id=%s AND creator_account_id=%s AND source_type='catalogue_asset' AND post_job IS NULL
                  AND publication_state IN ('published','removed') AND deleted_at IS NULL
                RETURNING content_id""",(asset,owner))
            if cur.fetchone() is None:
                raise ValueError("asset unavailable")
        return {"assetId":asset,"withdrawn":True}
    post = _id(payload["postId"])
    with connection.cursor() as cur:
        cur.execute("""SELECT publication_state FROM social_post
            WHERE post_id = %s AND creator_account_id = %s FOR UPDATE""", (post,owner))
        row = cur.fetchone()
        if not row:
            raise ValueError("post unavailable")
        if row[0] != "withdrawn":
            cur.execute("""UPDATE social_post SET publication_state = 'withdrawn',
                withdrawn_at = now(), updated_at = now() WHERE post_id = %s""", (post,))
            cur.execute("""UPDATE content_item SET publication_state = 'removed',
                updated_at = now() WHERE content_id = %s AND creator_account_id = %s""", (post,owner))
            # Never remove an independently published library item.
            cur.execute("""UPDATE content_item c SET publication_state='removed',updated_at=now()
                FROM social_post p WHERE p.post_id=%s AND c.creator_account_id=p.creator_account_id
                AND c.post_job IS NOT NULL AND (c.content_id=p.attachment_content_id
                  OR c.content_id=ANY(p.extra_image_ids))""",(post,))
    return {"postId":post,"withdrawn":True}


def delete_owned_content(connection, account_id, payload):
    """Owner-only, idempotent logical delete. Retain storage for existing lifecycle/audit."""
    owner = _id(account_id)
    if not isinstance(payload, dict) or set(payload) not in ({"postId"}, {"assetId"}):
        raise ValueError("postId or assetId required")
    if "postId" in payload:
        post = _id(payload["postId"])
        # Reuse the authorized withdrawal and attachment policy, then tombstone.
        withdraw_post(connection, owner, {"postId": post})
        with connection.cursor() as cur:
            cur.execute("""UPDATE content_item SET deleted_at=COALESCE(deleted_at,now()),
                updated_at=now() WHERE content_id=%s AND creator_account_id=%s
                AND source_type='social_post' AND deleted_at IS NULL""", (post,owner))
            cur.execute("""UPDATE content_item c SET deleted_at=COALESCE(c.deleted_at,now()),updated_at=now()
                FROM social_post p WHERE p.post_id=%s AND p.creator_account_id=%s
                AND c.creator_account_id=p.creator_account_id AND c.post_job IS NOT NULL
                AND c.deleted_at IS NULL AND (c.content_id=p.attachment_content_id
                  OR c.content_id=ANY(p.extra_image_ids))""", (post,owner))
        return {"postId":post,"deleted":True}

    asset = _id(payload["assetId"])
    with connection.cursor() as cur:
        # A carousel's privately staged attachments are deleted through the parent.
        # Do not race an in-flight uploader or invalidate the account's active avatar.
        cur.execute("""SELECT c.deleted_at FROM content_item c
            WHERE c.content_id=%s AND c.creator_account_id=%s
              AND c.source_type='catalogue_asset' AND c.post_job IS NULL
              FOR UPDATE OF c""", (asset,owner))
        row = cur.fetchone()
        if not row:
            raise ValueError("asset unavailable")
        if row[0] is not None:
            return {"assetId":asset,"deleted":True}
        cur.execute("""SELECT EXISTS (SELECT 1 FROM fluxhub_upload_session u
              WHERE u.content_id=%s AND u.creator_account_id=%s
                AND u.state IN ('created','uploading','uploaded','verification_pending')),
            EXISTS (SELECT 1 FROM mobster_profile_avatar a
              WHERE a.asset_id=%s AND a.account_id=%s)""", (asset,owner,asset,owner))
        uploading, avatar = cur.fetchone()
        if uploading:
            raise ValueError("Upload in progress. Cancel the upload before deleting.")
        if avatar:
            raise ValueError("Remove or change your profile photo before deleting this upload.")
        cur.execute("""UPDATE content_item SET publication_state='removed',
            deleted_at=COALESCE(deleted_at,now()),updated_at=now()
            WHERE content_id=%s AND creator_account_id=%s AND deleted_at IS NULL""", (asset,owner))
    return {"assetId":asset,"deleted":True}


def report_queue(connection, account_id, *, limit=25):
    from .comment_gifs import reference
    reviewer = _id(account_id)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    with connection.cursor() as cur:
        _moderator(cur,reviewer)
        cur.execute("""SELECT r.report_id,r.post_id,r.comment_id,r.reason,r.created_at,
            CASE WHEN r.comment_id IS NULL THEN COALESCE(sp.body_text,ci.title) ELSE c.body END,
            CASE WHEN r.comment_id IS NULL THEN COALESCE(sp.publication_state,ci.publication_state) ELSE c.state END,
            COALESCE(sp.post_type,ci.media_type,'external_video'),
            c.attachment_content_id,c.gallery_attachment_id,c.external_gif_provider,c.external_gif_key,c.external_gif_delivery
            FROM mobster_content_report r LEFT JOIN content_item ci ON ci.content_id=r.post_id
            LEFT JOIN social_post sp ON sp.post_id = r.post_id
            LEFT JOIN mobster_post_comment c ON c.comment_id = r.comment_id
            WHERE r.state = 'pending' AND r.reporter_id <> %s
              AND COALESCE(c.author_id,ci.creator_account_id) <> %s
            ORDER BY r.created_at,r.report_id LIMIT %s""", (reviewer,reviewer,limit))
        rows = cur.fetchall()
    return {"items":[{"reportId":str(r[0]),"postId":str(r[1]),
        "commentId":str(r[2]) if r[2] else None,"reason":r[3],"createdAt":r[4].isoformat(),
        "body":r[5],"contentState":r[6],"postType":r[7],
        "attachmentId":str(r[8] or r[9]) if r[8] or r[9] else None,
        "attachmentSource":"comment_gallery" if r[9] else "catalogue",
        "gif":reference(r[10],r[11],r[12] if len(r)>12 else None)} for r in rows]}


def review_report(connection, account_id, payload):
    reviewer = _id(account_id)
    if not isinstance(payload,dict) or set(payload) != {"reportId","decision"}:
        raise ValueError("reportId and decision required")
    identifier = _id(payload["reportId"])
    decision = payload["decision"]
    if decision not in ("dismissed","removed"):
        raise ValueError("invalid decision")
    with connection.cursor() as cur:
        _moderator(cur,reviewer)
        cur.execute("""SELECT r.reporter_id,r.post_id,r.comment_id,r.state,
            COALESCE(c.author_id,ci.creator_account_id)
            FROM mobster_content_report r LEFT JOIN content_item ci ON ci.content_id=r.post_id
            LEFT JOIN mobster_post_comment c ON c.comment_id = r.comment_id
            WHERE r.report_id = %s FOR UPDATE OF r""", (identifier,))
        row = cur.fetchone()
        if not row:
            raise ValueError("report unavailable")
        if reviewer in (str(row[0]),str(row[4])):
            raise ModeratorAccessDenied("independent reviewer required")
        if row[3] != "pending":
            if row[3] == decision:
                return {"reportId":identifier,"state":decision}
            raise ValueError("report already reviewed")
        if decision == "removed":
            if row[2]:
                cur.execute("""UPDATE mobster_post_comment SET state = 'removed',body = '', attachment_content_id=NULL, gallery_attachment_id=NULL,
                    external_gif_provider=NULL, external_gif_key=NULL, external_gif_delivery=NULL
                    WHERE comment_id = %s AND post_id = %s""",(row[2],row[1]))
            else:
                cur.execute("""UPDATE social_post SET publication_state = 'withdrawn',
                    withdrawn_at = COALESCE(withdrawn_at,now()),updated_at = now()
                    WHERE post_id = %s""",(row[1],))
                cur.execute("""UPDATE content_item SET publication_state = 'removed',
                    moderation_state = 'removed',updated_at = now() WHERE content_id = %s""",(row[1],))
        cur.execute("""UPDATE mobster_content_report SET state = %s,reviewer_id = %s,
            reviewed_at = now() WHERE report_id = %s""",(decision,reviewer,identifier))
    return {"reportId":identifier,"state":decision}
