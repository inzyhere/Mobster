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
