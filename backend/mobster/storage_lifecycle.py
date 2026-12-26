"""Conservative upload reservations and known abandoned staging cleanup."""
from __future__ import annotations
import os
import uuid


def staging_keys(owner, upload):
    owner, upload = str(uuid.UUID(str(owner))), str(uuid.UUID(str(upload)))
    return {"private/mobster/" + owner + "/" + upload,
            "private/fluxhub/" + owner + "/" + upload}


def quota_limits():
    # Initial guardrails, not a claim of the provider's actual free capacity.
    owner = int(os.environ.get("MOBSTER_STORAGE_ACCOUNT_QUOTA_BYTES", str(512 * 1024**2)))
    total = int(os.environ.get("MOBSTER_STORAGE_TOTAL_QUOTA_BYTES", str(1024**3)))
    if not 1 <= owner <= total <= 2**63 - 1:
        raise ValueError("invalid upload reservation limits")
    return owner, total


def reserve_capacity(cur, owner, size, *, owner_limit, total_limit):
    # Serialize new reservations across accounts, never existing uploads or reads.
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("mobster:storage-reservation:v1",))
    cur.execute("""SELECT COALESCE(sum(expected_size_bytes) FILTER
                         (WHERE creator_account_id = %s),0),
                         COALESCE(sum(expected_size_bytes),0)
                  FROM (
                    SELECT creator_account_id, expected_size_bytes FROM fluxhub_upload_session
                    WHERE staging_cleaned_at IS NULL
                    UNION ALL
                    SELECT author_id, size_bytes FROM mobster_comment_media
                    UNION ALL
                    SELECT owner_id, reserved_bytes FROM mobster_video_thumbnail
                    UNION ALL
                    SELECT owner_id, reserved_bytes FROM mobster_video_rendition
                    UNION ALL
                    SELECT owner_id, reserved_bytes FROM mobster_hls_package
                  ) reserved""", (owner,))
    owner_used, total_used = cur.fetchone()
    return int(owner_used) + size <= owner_limit and int(total_used) + size <= total_limit


def cleanup_abandoned(connection, storage, *, limit=10):
    """Only exact known staging keys, after a 24-hour post-expiry grace.

    Commit after each object. If deletion or its DB acknowledgement fails,
    the reservation remains charged and can be retried idempotently.
    """
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("cleanup limit must be 1 to 50")
    provider = getattr(storage, "PROVIDER", None)
    if not isinstance(provider, str) or not callable(getattr(storage, "abort_upload", None)):
        raise ValueError("cleanup requires a configured upload provider")
    cleaned, skipped = 0, 0
    seen = []
    for _ in range(limit):
        try:
            with connection.cursor() as cur:
                cur.execute("""SELECT upload_id,creator_account_id,storage_upload_id,storage_object_key
                    FROM fluxhub_upload_session u
                    WHERE staging_cleaned_at IS NULL AND content_id IS NULL
                      AND storage_provider = %s
                      AND state IN ('created','uploading','uploaded','verification_pending',
                                    'rejected','expired','aborted')
                      AND expires_at < clock_timestamp() - interval '24 hours'
                      AND NOT (upload_id = ANY(%s::uuid[]))
                      AND NOT EXISTS (SELECT 1 FROM fluxhub_content_storage_location l
                        WHERE l.provider_key = u.storage_provider
                          AND l.provider_object_ref = u.storage_object_key
                          AND l.state <> 'deleted')
                    ORDER BY expires_at,upload_id FOR UPDATE OF u SKIP LOCKED LIMIT 1""",
                    (provider,seen))
                row = cur.fetchone()
                if not row:
                    connection.commit()
                    break
                upload, owner, storage_id, key = row
                seen.append(str(upload))
                if key not in staging_keys(owner,upload):
                    skipped += 1
                    connection.rollback()
                    continue
                # The row lock prevents finalization/resume during deletion.
                storage.abort_upload(storage_upload_id=storage_id,object_key=key)
                cur.execute("""UPDATE fluxhub_upload_session
                    SET staging_cleaned_at = clock_timestamp(),
                        state = CASE WHEN state IN ('rejected','aborted') THEN state ELSE 'expired' END,
                        updated_at = clock_timestamp()
                    WHERE upload_id = %s AND content_id IS NULL AND staging_cleaned_at IS NULL""",
                    (upload,))
                if cur.rowcount != 1:
                    raise RuntimeError("cleanup reservation changed")
            connection.commit()
            cleaned += 1
        except Exception:
            connection.rollback()
            raise
    return {"cleaned":cleaned,"skipped":skipped}


def expire_post_drafts(connection, limit=10):
    """Queue only abandoned post-exclusive origins for the storage deletion ledger.

    Take the same row lock as publication. Do not release quota before the
    provider confirms deletion. Never call staging cleanup on immutable media.
    """
    with connection.cursor() as cur:
        cur.execute("""WITH expired AS (
              SELECT content_id FROM content_item
              WHERE post_job IS NOT NULL AND publication_state='draft'
                AND updated_at < clock_timestamp()-interval '7 days'
              ORDER BY updated_at LIMIT %s FOR UPDATE SKIP LOCKED
            ), removed AS (
              UPDATE content_item SET publication_state='removed',updated_at=now()
              FROM expired WHERE content_item.content_id=expired.content_id
              RETURNING content_item.content_id
            )
            UPDATE fluxhub_content_storage_location l
            SET state='deletion_pending',deletion_status='pending'
            FROM removed WHERE l.content_id=removed.content_id
              AND l.provider_class='platform' AND l.location_role='origin'
              AND l.deletion_status='not_requested'""", (limit,))
        return cur.rowcount


def cleanup_post_drafts(connection, storage, limit=10):
    """Retire only never-published, expired post transfers, one locked origin at a time."""
    if not callable(getattr(storage, "delete_expired_post_upload", None)):
        return 0
    cleaned = 0
    for _ in range(limit):
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("""SELECT c.content_id, u.upload_id, c.creator_account_id,
                       u.verified_sha256, u.object_version, l.storage_location_id
                FROM content_item c
                JOIN fluxhub_upload_session u ON u.content_id=c.content_id
                    AND u.creator_account_id=c.creator_account_id
                JOIN fluxhub_content_storage_location l ON l.content_id=c.content_id
                    AND l.content_sha256=u.verified_sha256 AND l.provider_key=u.storage_provider
                    AND l.provider_object_ref=u.storage_object_key
                WHERE c.post_job IS NOT NULL AND c.publication_state='removed'
                  AND c.published_at IS NULL AND c.visibility='private'
                  AND c.source_type='catalogue_asset' AND u.state='verified'
                  AND u.storage_provider=%s AND u.staging_cleaned_at IS NULL
                  AND u.expires_at < clock_timestamp()-interval '24 hours'
                  AND u.storage_object_key='private/fluxhub/immutable/' || c.content_id::text || '/' || u.verified_sha256
                  AND l.state='deletion_pending' AND l.deletion_status='pending'
                  AND l.provider_class='platform' AND l.location_role='origin'
                  AND (l.retention_until IS NULL OR l.retention_until<clock_timestamp())
                  AND NOT EXISTS (SELECT 1 FROM social_post p WHERE p.attachment_content_id=c.content_id
                     OR (cardinality(p.extra_image_ids)>0 AND p.extra_image_ids @> ARRAY[c.content_id]))
                ORDER BY c.updated_at LIMIT 1 FOR UPDATE OF c,u,l SKIP LOCKED""", (storage.PROVIDER,))
            row = cur.fetchone()
            if not row:
                break
            cid, upload, owner, digest, version, location = row
            storage.delete_expired_post_upload(owner, upload, cid, digest, version)
            cur.execute("""UPDATE fluxhub_content_storage_location
                SET state='deleted',deletion_status='confirmed',updated_at=now()
                WHERE storage_location_id=%s""", (location,))
            cur.execute("UPDATE fluxhub_upload_session SET staging_cleaned_at=now() WHERE upload_id=%s", (upload,))
            cleaned += 1
    return cleaned


def run_staging_maintenance(connection, storage, *, limit=10):
    """One bounded pass shared with the dedicated worker; no scanner dependency.

    Expiration is committed first because the deletion ledger must survive a
    restart. The existing deletion helpers lock candidates and confirm
    storage operations before releasing quota.
    """
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("cleanup limit must be 1 to 50")
    result = {"expired": None, "post_cleaned": None, "cleaned": None, "skipped": None,
              "errors": []}
    # One unavailable provider object must not starve the other lifecycle lane.
    try:
        expired = expire_post_drafts(connection, limit=limit)
        connection.commit()
        result["expired"] = expired
    except Exception:
        connection.rollback()
        result["errors"].append("expire_post_drafts")
    try:
        result["post_cleaned"] = cleanup_post_drafts(connection, storage, limit=limit)
    except Exception:
        connection.rollback()
        result["errors"].append("cleanup_post_drafts")
    try:
        result.update(cleanup_abandoned(connection, storage, limit=limit))
    except Exception:
        connection.rollback()
        result["errors"].append("cleanup_abandoned")
    return result
