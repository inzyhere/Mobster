"""Role discovery and read-only safety status for native moderation."""
from .notification_service import _id
from .comment_service import _moderator


def review_access(connection, account_id):
    with connection.cursor() as cur:
        cur.execute("""SELECT can_review_content, can_review_rights
            FROM fluxhub_moderator WHERE account_id = %s AND active = TRUE""", (_id(account_id),))
        row = cur.fetchone()
    return {"content": bool(row and row[0]), "rights": bool(row and row[1])}


def safety_queue(connection, account_id, *, limit=25):
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    reviewer = _id(account_id)
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT c.content_id, c.title, c.media_type, c.safety_state,
            c.availability_state, c.created_at, j.state, j.attempts, j.last_error_code
            FROM content_item c LEFT JOIN LATERAL (
                SELECT o.state,o.attempts,o.last_error_code
                FROM fluxhub_upload_outbox o WHERE o.content_id = c.content_id
                  AND o.event_type = 'scan_file'
                ORDER BY o.created_at DESC LIMIT 1
            ) j ON TRUE
            WHERE c.source_type = 'catalogue_asset' AND c.deleted_at IS NULL
              AND c.publication_state = 'draft'
              AND c.safety_state IN ('pending','failed','quarantined','stale')
            ORDER BY c.created_at, c.content_id LIMIT %s""", (limit,))
        rows = cur.fetchall()
    return {"items": [{"contentId": str(r[0]), "title": r[1], "mediaType": r[2],
        "safetyState": r[3], "availabilityState": r[4],
        "createdAt": r[5].isoformat(), "scanJobState": r[6],
        "scanAttempts": r[7], "scanError": r[8]} for r in rows]}


def preview_asset(connection, account_id, asset_id, storage):
    """Review-only grant; never grant staging, quarantined or self-owned media."""
    import re
    from urllib.parse import urlsplit
    reviewer, asset = _id(account_id), _id(asset_id)
    with connection.cursor() as cur:
        _moderator(cur, reviewer)
        cur.execute("""SELECT u.storage_object_key,u.object_version,u.verified_sha256,
                     c.mime_type,c.media_type
            FROM content_item c JOIN fluxhub_upload_session u ON u.content_id = c.content_id
              AND u.creator_account_id = c.creator_account_id
            WHERE c.content_id = %s AND c.creator_account_id <> %s
              AND c.source_type = 'catalogue_asset' AND c.deleted_at IS NULL
              AND c.publication_state IN ('draft','published')
              AND c.moderation_state IN ('pending','approved','limited')
              AND c.safety_state = 'clean' AND c.availability_state = 'available'
              AND u.state = 'verified'
              AND (SELECT s.verdict FROM content_safety_assessment s
                   WHERE s.content_id = c.content_id AND s.sha256 = u.verified_sha256
                   ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1) = 'clean'""",
            (asset, reviewer))
        row = cur.fetchone()
    from .private_media_gateway import protected_asset
    if not row or storage is None or protected_asset(connection,asset):
        return None
    key, version, digest, mime, kind = row
    from .public_media_policy import MEDIA, AUDIO, VIDEO
    allowed = {"image": MEDIA - AUDIO - VIDEO, "video": VIDEO, "audio": AUDIO}
    if mime not in allowed.get(kind, set()):
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    if key != "private/fluxhub/immutable/" + asset + "/" + digest:
        return None
    if not isinstance(version, str) or not version.startswith("sha256:" + digest + ":"):
        return None
    try:
        if storage.get_object_version(key,digest) != version:
            return None
        url, lifetime = storage.create_media_url(key,mime,expires_in=120)
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
            return None
        if type(lifetime) is not int or not 1 <= lifetime <= 120:
            return None
    except Exception:
        return None
    return {"assetId":asset,"url":url,"mimeType":mime,"mediaType":kind,"expiresInSeconds":lifetime}
