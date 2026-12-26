"""Upload policy shared by the platform API and Android.

A policy snapshot is advisory; create_session still reserves capacity under
the existing transaction lock. Platform limits are reservation budgets, not a
claim about provider billing or actual free storage. Creator uploads remain
disabled until verified cost and immutable-delivery evidence exists.
"""
import os

from .storage_lifecycle import quota_limits

MAX_UPLOAD_FILE_BYTES = 1024**3
DEFAULT_PROCESSING_LIMIT = MAX_UPLOAD_FILE_BYTES
# Retain valid legacy configuration but clamp it to the product ceiling.
MAX_CONFIGURED_PROCESSING_LIMIT = 5 * 1024**3


def processing_limit():
    """Bound direct transfer size; provider quota and request timeouts still apply."""
    raw = os.getenv("MOBSTER_IMMEDIATE_PROCESSING_LIMIT_BYTES",
                    str(DEFAULT_PROCESSING_LIMIT))
    try:
        limit = int(raw)
    except (TypeError, ValueError):
        return 0
    return min(limit, MAX_UPLOAD_FILE_BYTES) if 1 <= limit <= MAX_CONFIGURED_PROCESSING_LIMIT else 0


def platform_remaining(cur, owner):
    owner_limit, total_limit = quota_limits()
    cur.execute("""SELECT COALESCE(sum(expected_size_bytes) FILTER
                         (WHERE creator_account_id=%s),0),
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
    return max(0, min(owner_limit-int(owner_used), total_limit-int(total_used)))


def platform_upload_policy(connection, owner, storage, configured_max):
    from .public_media_policy import MEDIA
    from .direct_publication import direct_storage_ready
    from .upload_service import UploadStorageUnavailable
    limit = 0
    ready = False
    if storage is not None and processing_limit() > 0:
        try:
            direct_storage_ready(storage)
            ready = True
        except UploadStorageUnavailable:
            pass
    if ready:
        with connection.cursor() as cur:
            limit = min(processing_limit(), int(configured_max), platform_remaining(cur, owner))
    return {"provider": "neon_object_storage", "maxUploadBytes": max(0, limit),
            "uploadAvailable": limit > 0, "verificationAvailable": False, "directPublication": ready,
            "acceptedMimeTypes": sorted(MEDIA),
            "creatorCloudUploadAvailable": False,
            "providerFreeCapacityBytes": None}
