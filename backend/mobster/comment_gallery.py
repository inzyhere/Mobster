"""Comment-only image submission and authorization, separate from catalogue assets."""
import base64
import binascii
import hashlib
import json
from urllib.parse import urlsplit

from .comment_image import MAX_BYTES, FORMATS, normalize_comment_image
from .comment_service import _eligible, _check_parent, _check_reply_target, _moderator, _lock_submission
from .notification_service import _id
from .storage_lifecycle import quota_limits, reserve_capacity
from .upload_service import UploadStorageUnavailable, UploadTooLarge

MAX_REQUEST_BYTES = ((MAX_BYTES + 2) // 3) * 4 + 16384


def _decode(payload):
    required = {"postId", "commentId", "body", "mimeType", "data"}
    if not isinstance(payload, dict) or not required <= set(payload) or set(payload) - required - {"parentId", "replyToId"}:
        raise ValueError("invalid comment image request")
    owner_post = _id(payload["postId"])
    identifier = _id(payload["commentId"])
    parent = _id(payload["parentId"]) if "parentId" in payload else None
    target = _id(payload["replyToId"]) if "replyToId" in payload else None
    if target is not None and (parent is None or target == parent):
        raise ValueError("reply target unavailable")
    body, mime, encoded = payload["body"], payload["mimeType"], payload["data"]
    if (not isinstance(body, str) or len(body.strip()) > 2000 or "\0" in body
            or not isinstance(mime, str) or mime not in FORMATS
            or not isinstance(encoded, str) or len(encoded) > ((MAX_BYTES + 2) // 3) * 4):
        raise ValueError("invalid comment image")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("invalid image encoding") from exc
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("invalid image size")
    parts = [owner_post, identifier, parent, body.strip(), mime, hashlib.sha256(raw).hexdigest()]
    if target is not None:
        parts.append(target)
    request = json.dumps(parts, separators=(",", ":"))
    return owner_post, identifier, parent, body.strip(), mime, raw, hashlib.sha256(request.encode()).hexdigest()


def _lock(cur, identifier):
    _lock_submission(cur, identifier)


def submit_gallery_comment(connection, account_id, payload, storage):
    owner = _id(account_id)
    post, identifier, parent, body, mime, raw, request_hash = _decode(payload)
    target = _id(payload["replyToId"]) if "replyToId" in payload else None
    if not callable(getattr(storage, "put_comment_image", None)):
        raise UploadStorageUnavailable("comment storage unavailable")
    # Authorize before expensive decoding and reserve a stable private object key.
    with connection.cursor() as cur:
        _eligible(cur, owner, post)
        if parent:
            _check_parent(cur, post, owner, parent)
        _check_reply_target(cur, post, owner, parent, target)
    # End read transaction before acquiring the shared submission lock.
    connection.commit()
    normalized = normalize_comment_image(raw, mime)
    digest = hashlib.sha256(normalized).hexdigest()
    key = "private/mobster/comment-media/" + owner + "/" + identifier + "/" + digest
    with connection.cursor() as cur:
        _lock(cur, identifier)
        _eligible(cur, owner, post)
        if parent:
            _check_parent(cur, post, owner, parent)
        _check_reply_target(cur, post, owner, parent, target)
        cur.execute("""SELECT author_id::text, request_sha256, normalized_sha256, storage_key
                       FROM mobster_comment_media WHERE media_id=%s FOR UPDATE""", (identifier,))
        reservation = cur.fetchone()
        if reservation is not None and tuple(reservation) != (owner, request_hash, digest, key):
            raise ValueError("comment submission unavailable")
        cur.execute("""SELECT author_id::text, state, gallery_attachment_id::text
                       FROM mobster_post_comment WHERE comment_id=%s""", (identifier,))
        existing = cur.fetchone()
        if existing:
            if reservation is None or existing[0] != owner or existing[2] != identifier:
                raise ValueError("comment submission unavailable")
            return {"commentId": identifier, "state": existing[1]}
        if reservation is None:
            owner_limit, total_limit = quota_limits()
            if not reserve_capacity(cur, owner, len(normalized), owner_limit=owner_limit, total_limit=total_limit):
                raise UploadTooLarge("comment storage quota reached")
            cur.execute("""INSERT INTO mobster_comment_media
                (media_id,author_id,post_id,request_sha256,normalized_sha256,mime_type,size_bytes,storage_key)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (identifier,owner,post,request_hash,digest,mime,len(normalized),key))
        cur.execute("UPDATE mobster_comment_media SET touched_at=clock_timestamp() WHERE media_id=%s",
                    (identifier,))
    # Persist the reservation before remote I/O. A failed transfer remains charged
    # and is safely retryable using the same identifier and exact input.
    connection.commit()
    with connection.cursor() as cur:
        _lock(cur, identifier)
        _eligible(cur, owner, post)
        if parent:
            _check_parent(cur, post, owner, parent)
        _check_reply_target(cur, post, owner, parent, target)
        cur.execute("""SELECT state, gallery_attachment_id::text FROM mobster_post_comment
                       WHERE comment_id=%s AND author_id=%s""", (identifier,owner))
        existing = cur.fetchone()
        if existing:
            if existing[1] != identifier:
                raise ValueError("comment submission unavailable")
            return {"commentId": identifier, "state": existing[0]}
        cur.execute("""SELECT 1 FROM mobster_comment_media WHERE media_id=%s
            AND author_id=%s AND request_sha256=%s AND normalized_sha256=%s
            AND storage_key=%s FOR UPDATE""", (identifier,owner,request_hash,digest,key))
        if not cur.fetchone():
            raise ValueError("comment reservation expired; retry submission")
        try:
            version = storage.put_comment_image(key, normalized, mime, digest)
        except Exception as exc:
            raise UploadStorageUnavailable("comment image transfer unavailable") from exc
        if not isinstance(version, str) or not version.startswith("sha256:" + digest + ":"):
            raise UploadStorageUnavailable("comment image integrity unavailable")
        cur.execute("UPDATE mobster_comment_media SET object_version=%s,touched_at=clock_timestamp() WHERE media_id=%s",
                    (version,identifier))
        cur.execute("""INSERT INTO mobster_post_comment
            (comment_id,post_id,author_id,body,parent_id,reply_to_id,gallery_attachment_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (identifier,post,owner,body,parent,target,identifier))
    return {"commentId": identifier, "state": "pending"}


def gallery_grant(connection, account_id, identifier, storage, *, moderation=False, report_id=None):
    viewer, identifier = _id(account_id), _id(identifier)
    with connection.cursor() as cur:
        if moderation:
            _moderator(cur, viewer)
        cur.execute("""SELECT m.storage_key,m.mime_type,m.normalized_sha256,m.object_version,
                              c.author_id::text,c.post_id::text,c.parent_id::text,c.state
                       FROM mobster_comment_media m
                       JOIN mobster_post_comment c ON c.gallery_attachment_id=m.media_id
                         AND c.author_id=m.author_id AND c.post_id=m.post_id
                       JOIN fluxhub_account a ON a.account_id=c.author_id AND a.account_status='active'
                       WHERE m.media_id=%s AND m.object_version IS NOT NULL
                         AND c.state IN ('pending','approved')
                       FOR SHARE OF m,c,a""", (identifier,))
        row = cur.fetchone()
        if not row:
            raise ValueError("comment attachment unavailable")
        key,mime,digest,version,author,post,parent,state = row
        from .private_media_gateway import protected_asset, protected_author
        if protected_asset(connection,post) or protected_author(cur,author):
            raise ValueError("private comment attachments unavailable")
        if moderation:
            if (state != ("approved" if report_id else "pending")) or author == viewer:
                raise ValueError("comment attachment unavailable")
            if report_id:
                cur.execute("""SELECT 1 FROM mobster_content_report
                    WHERE report_id=%s AND comment_id=%s AND post_id=%s
                      AND state='pending' AND reporter_id<>%s FOR SHARE""",
                    (_id(report_id),identifier,post,viewer))
                if not cur.fetchone():
                    raise ValueError("report preview unavailable")
            _eligible(cur, author, post)
            if parent:
                _check_parent(cur, post, author, parent)
        else:
            if state != "approved" and author != viewer:
                raise ValueError("comment attachment unavailable")
            _eligible(cur, viewer, post)
            if parent:
                _check_parent(cur, post, viewer, parent)
            cur.execute("""SELECT 1 FROM account_block WHERE
                (blocker_account_id=%s AND blocked_account_id=%s) OR
                (blocker_account_id=%s AND blocked_account_id=%s)""", (viewer,author,author,viewer))
            if cur.fetchone():
                raise ValueError("comment attachment unavailable")
    try:
        if storage.get_object_version(key, digest) != version:
            raise ValueError("comment attachment changed")
        url, lifetime = storage.create_media_url(key, mime, expires_in=60)
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("invalid media URL")
    except Exception as exc:
        raise UploadStorageUnavailable("comment attachment unavailable") from exc
    return {"assetId": identifier, "mediaType": "image", "mimeType": mime,
            "url": url, "expiresInSeconds": lifetime}


def moderator_attachment_grant(connection, account_id, identifier, payload, storage, delivery):
    """Preview only a reviewable comment, or a report assigned to no conflicted reviewer."""
    from .comment_service import _check_attachment
    from .creator_assets import resolve_asset
    reviewer, identifier = _id(account_id), _id(identifier)
    if not isinstance(payload,dict) or set(payload) not in (set(), {"reportId"}):
        raise ValueError("invalid review preview request")
    report_id = _id(payload["reportId"]) if "reportId" in payload else None
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT author_id::text,post_id::text,state,attachment_content_id::text,
                              gallery_attachment_id::text
            FROM mobster_post_comment WHERE comment_id=%s FOR SHARE""",(identifier,))
        row = cur.fetchone()
        if not row or row[0] == reviewer or row[2] != ("approved" if report_id else "pending"):
            raise ValueError("comment attachment unavailable")
        author, post, state, asset, gallery = row
        if report_id:
            cur.execute("""SELECT 1 FROM mobster_content_report
                WHERE report_id=%s AND comment_id=%s AND post_id=%s
                  AND state='pending' AND reporter_id<>%s FOR SHARE""",
                (report_id,identifier,post,reviewer))
            if not cur.fetchone():
                raise ValueError("report preview unavailable")
        _eligible(cur,author,post)
        if asset:
            _check_attachment(cur,author,asset)
    if gallery:
        return gallery_grant(connection,reviewer,gallery,storage,moderation=True,report_id=report_id)
    if asset:
        result = resolve_asset(connection,reviewer,asset,delivery)
        if result is not None and result["mediaType"] == "image":
            return result
    raise ValueError("comment attachment unavailable")
