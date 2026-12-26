"""Owner-authorized retrieval of private uploaded assets."""
from __future__ import annotations

import uuid


def create_owner_download_url(connection, storage, creator_account_id, content_id, *, expires_in_seconds=300):
    try:
        creator_id = str(uuid.UUID(str(creator_account_id)))
        asset_id = str(uuid.UUID(str(content_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("valid creator and content IDs are required")

    with connection.cursor() as cur:
        cur.execute(
            """SELECT c.title, c.mime_type, u.storage_object_key
               FROM content_item c
               JOIN fluxhub_upload_session u ON u.content_id = c.content_id
               WHERE c.content_id = %s
                 AND c.creator_account_id = %s
                 AND c.source_type = 'catalogue_asset'
                 AND c.deleted_at IS NULL
                 AND c.publication_state <> 'removed'
                 AND c.availability_state = 'available'
                 AND c.safety_state <> 'quarantined'
                 AND u.creator_account_id = c.creator_account_id
                 AND u.state = 'verified'
               LIMIT 1""",
            (asset_id, creator_id),
        )
        row = cur.fetchone()

    if not row:
        raise ValueError("owned downloadable asset not found")
    display_name, mime_type, object_key = row
    url, lifetime = storage.create_download_url(
        object_key, display_name, mime_type, expires_in_seconds
    )
    return {
        "contentId": asset_id,
        "fileName": display_name,
        "mimeType": mime_type,
        "downloadUrl": url,
        "expiresInSeconds": lifetime,
    }


def create_published_owner_download(connection, delivery, creator_account_id, content_id, *, post=False):
    """Grant original bytes only to the verified owner of a public, approved asset."""
    from .creator_assets import PUBLIC_MEDIA_GATE, resolve_asset
    import re

    owner = str(uuid.UUID(str(creator_account_id)))
    requested = str(uuid.UUID(str(content_id)))
    asset = requested
    with connection.cursor() as cur:
        if post:
            cur.execute("""SELECT sp.attachment_content_id FROM social_post sp
                JOIN content_item p ON p.content_id=sp.post_id
                WHERE sp.post_id=%s AND sp.creator_account_id=%s
                  AND p.creator_account_id=%s AND sp.visibility='public'
                  AND sp.publication_state='published' AND p.publication_state='published'
                  AND p.visibility='public' AND p.moderation_state='approved'
                  AND p.rights_state='cleared' AND p.safety_state IN ('clean','unscanned')
                  AND p.availability_state='available' AND p.deleted_at IS NULL""",
                (requested, owner, owner))
            attached = cur.fetchone()
            if not attached or not attached[0]:
                raise PermissionError("published owner media unavailable")
            asset = str(attached[0])
        cur.execute("""SELECT c.title, c.mime_type, u.verified_sha256, u.actual_size_bytes
            FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            WHERE c.content_id=%s AND c.creator_account_id=%s
              AND u.creator_account_id=c.creator_account_id AND u.state='verified'
              AND a.account_status='active' AND """ + PUBLIC_MEDIA_GATE + " LIMIT 1", (asset, owner))
        row = cur.fetchone()
    if not row:
        raise PermissionError("published owner media unavailable")
    name, mime, digest, size = row
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or not size or int(size) <= 0:
        raise PermissionError("verified media bytes unavailable")
    grant = resolve_asset(connection, owner, asset, delivery)
    if not grant or grant.get("mimeType") != mime:
        raise PermissionError("published media delivery unavailable")
    return {"contentId": asset, "requestedId": requested, "fileName": name,
            "mimeType": mime, "sha256": digest, "sizeBytes": int(size),
            "downloadUrl": grant["url"], "expiresInSeconds": grant["expiresInSeconds"]}
