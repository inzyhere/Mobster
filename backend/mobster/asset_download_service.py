"""Owner retrieval and explicitly authorized public catalogue downloads."""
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

    from .private_media_gateway import protected_asset
    if not row or protected_asset(connection,asset_id):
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


# The latest accepted public-domain declaration is independently reviewed. A
# generic rights-to-publish attestation is not permission to distribute bytes.
PUBLIC_DOMAIN = """EXISTS (
    SELECT 1 FROM content_asset_rights_declaration d
    WHERE d.content_id=c.content_id AND d.creator_account_id=c.creator_account_id
      AND d.rights_basis='public_domain' AND d.review_state='accepted' AND d.attested
      AND NOT EXISTS (SELECT 1 FROM content_asset_rights_declaration n
          WHERE n.content_id=c.content_id AND n.declaration_version>d.declaration_version)
)"""
OPT_IN = """EXISTS (SELECT 1 FROM mobster_visual_download_permission d
    WHERE d.content_id=c.content_id AND d.creator_account_id=c.creator_account_id
      AND d.object_sha256=u.verified_sha256)"""


def visual_download_policy(connection, account_id, content_id, payload=None):
    """Read or update the creator's explicit opt-in for independently downloadable visual media."""
    from .creator_assets import PUBLIC_MEDIA_GATE
    actor, asset = str(uuid.UUID(str(account_id))), str(uuid.UUID(str(content_id)))
    if payload is not None and (not isinstance(payload, dict)
            or payload not in ({"enabled": True, "attested": True}, {"enabled": False})
            or type(payload.get("enabled")) is not bool
            or (payload["enabled"] and payload.get("attested") is not True)):
        raise ValueError("explicit offline distribution attestation required")
    with connection.cursor() as cur:
        # Denied edits never disclose whether the requested asset exists.
        cur.execute("""SELECT u.verified_sha256, """ + PUBLIC_DOMAIN + ", " + OPT_IN + """
            FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
            WHERE c.content_id=%s AND c.creator_account_id=%s
              AND c.media_type IN ('image','video') AND u.state='verified'
              AND u.creator_account_id=c.creator_account_id
              AND mobster_audience(%s,c.creator_account_id,'signed_in')
              AND """ + PUBLIC_MEDIA_GATE + " LIMIT 1 FOR UPDATE OF c", (asset, actor, actor))
        row = cur.fetchone()
        if not row or not row[0]:
            raise PermissionError("published visual media unavailable")
        digest, public_domain, opted_in = row
        if payload is not None:
            if payload["enabled"]:
                cur.execute("""INSERT INTO mobster_visual_download_permission
                    (content_id,creator_account_id,object_sha256)
                    VALUES(%s,%s,%s) ON CONFLICT(content_id) DO UPDATE SET
                    object_sha256=excluded.object_sha256, granted_at=now()""", (asset, actor, digest))
                opted_in = True
            else:
                cur.execute("DELETE FROM mobster_visual_download_permission WHERE content_id=%s AND creator_account_id=%s", (asset, actor))
                opted_in = False
    return {"contentId": asset, "enabled": bool(opted_in), "publicDomain": bool(public_domain)}


def create_published_owner_download(connection, delivery, creator_account_id, content_id, *, post=False):
    """Grant verified bytes to the owner or an eligible viewer with distribution rights."""
    from .creator_assets import PUBLIC_MEDIA_GATE, resolve_asset
    from .community_service import resolve_post_media
    import re

    viewer = str(uuid.UUID(str(creator_account_id)))
    requested = str(uuid.UUID(str(content_id)))
    asset = requested
    with connection.cursor() as cur:
        if post:
            cur.execute("""SELECT sp.attachment_content_id FROM social_post sp
                JOIN content_item p ON p.content_id=sp.post_id
                WHERE sp.post_id=%s AND p.creator_account_id=sp.creator_account_id
                  AND sp.visibility='public'
                  AND sp.publication_state='published' AND p.publication_state='published'
                  AND p.visibility='public' AND p.moderation_state='approved'
                  AND p.rights_state='cleared' AND p.safety_state IN ('clean','unscanned')
                  AND p.availability_state='available' AND p.deleted_at IS NULL
                  AND mobster_audience(%s,sp.creator_account_id,'signed_in')""",
                (requested, viewer))
            attached = cur.fetchone()
            if not attached or not attached[0]:
                raise PermissionError("published media unavailable")
            asset = str(attached[0])
        cur.execute("""SELECT c.title, c.mime_type, u.verified_sha256, u.actual_size_bytes
            FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            WHERE c.content_id=%s
              AND u.creator_account_id=c.creator_account_id AND u.state='verified'
              AND a.account_status='active'
              AND mobster_audience(%s,c.creator_account_id,'signed_in')
              AND (c.creator_account_id=%s OR
                (c.media_type IN ('image','video')
                 AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p
                   WHERE p.account_id=c.creator_account_id AND p.account_mode='private')
                 AND (""" + PUBLIC_DOMAIN + " OR " + OPT_IN + "))) AND "
            + PUBLIC_MEDIA_GATE + " LIMIT 1", (asset, viewer, viewer))
        row = cur.fetchone()
    from .private_media_gateway import protected_asset
    if not row or protected_asset(connection,asset):
        raise PermissionError("published media unavailable for download")
    name, mime, digest, size = row
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) or not size or int(size) <= 0:
        raise PermissionError("verified media bytes unavailable")
    grant = (resolve_post_media(connection, viewer, requested, delivery)
             if post else resolve_asset(connection, viewer, asset, delivery))
    if (not grant or grant.get("mimeType") != mime
            or (post and grant.get("attachmentContentId") != asset)):
        raise PermissionError("published media delivery unavailable")
    return {"contentId": asset, "requestedId": requested, "fileName": name,
            "mimeType": mime, "sha256": digest, "sizeBytes": int(size),
            "downloadUrl": grant["url"], "expiresInSeconds": grant["expiresInSeconds"]}
