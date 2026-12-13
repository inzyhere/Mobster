"""Conservative recovery of known abandoned creator multipart uploads.

Run only with a backend-supplied spending/cleanup authorization callback.
Never delete completed objects, list unrelated keys, or release reservations
on elapsed time alone. Unknown initiation outcomes need separate reconciliation.
"""
from datetime import datetime, timedelta, timezone

from botocore.exceptions import ClientError

from .creator_multipart_store import load_multipart_target
from .creator_storage_router import resolve_creator_transfer


def _gone(exc):
    return isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") == "NoSuchUpload"


def confirm_abandoned(transfer, target):
    """Prove the specific upload and all versions of its exact key are absent.

    A truncated listing or missing permission is not evidence of absence.
    Do not delete even a completed but unpublished version in this routine.
    """
    transfer._check(target)
    client = transfer.client
    try:
        client.list_parts(Bucket=target.bucket, Key=target.key,
                          UploadId=target.provider_upload_id, MaxParts=1)
        return False
    except ClientError as exc:
        if not _gone(exc):
            raise
    pending = client.list_multipart_uploads(Bucket=target.bucket,
                                            Prefix=target.key, MaxUploads=100)
    if pending.get("IsTruncated") is not False:
        return False
    if any(row.get("Key") == target.key for row in pending.get("Uploads", [])):
        return False
    versions = client.list_object_versions(Bucket=target.bucket,
                                           Prefix=target.key, MaxKeys=100)
    if versions.get("IsTruncated") is not False:
        return False
    return not any(row.get("Key") == target.key
                   for group in ("Versions", "DeleteMarkers")
                   for row in versions.get(group, []))


def cleanup_one(connection_factory, store, owner, upload_id, authorize_cleanup,
                *, resolver=resolve_creator_transfer, now=None):
    """Internal cleanup job for an exact recorded session, never arbitrary keys.

    A conservative 24-hour grace follows upload expiry and the last state
    transition, so outstanding grants and in-flight transfers can settle.
    The provider account must explicitly be eligible for cleanup operations.
    """
    now = now or datetime.now(timezone.utc)
    with connection_factory() as db:
        target, subject, state, expires, bucket_id = load_multipart_target(db, owner, upload_id, lock=True)
        if state not in {"uploading", "aborting", "aborted"}:
            return False
        if expires > now - timedelta(hours=24):
            return False
        with db.cursor() as cur:
            cur.execute("""SELECT s.updated_at,r.released_at
                FROM mobster_creator_multipart_session s
                JOIN mobster_creator_storage_reservation r USING(upload_id)
                WHERE s.upload_id=%s AND s.owner_account_id=%s""", (target.upload_id,target.owner))
            row = cur.fetchone()
            if not row or row[1] is not None or row[0] > now - timedelta(hours=24):
                return False
        if authorize_cleanup(target.owner,target.connection_id,target.provider,subject) is not True:
            return False
        transfer = resolver(store,target.owner,target.connection_id,expected_provider=target.provider,
            expected_subject=subject,expected_bucket=target.bucket,expected_bucket_id=bucket_id)
        # Keep the transaction/row lock across bounded provider calls: no
        # concurrent grant or completion can race this cleanup attempt.
        if state != "aborted":
            try:
                transfer.abort(target)
            except ClientError as exc:
                if not _gone(exc):
                    raise
        if not confirm_abandoned(transfer,target):
            return False
        with db.cursor() as cur:
            cur.execute("""UPDATE mobster_creator_multipart_session SET state='aborted',
                updated_at=clock_timestamp() WHERE upload_id=%s AND owner_account_id=%s""",
                (target.upload_id,target.owner))
            if cur.rowcount != 1:
                raise RuntimeError("cleanup session changed")
            cur.execute("""UPDATE mobster_creator_storage_reservation SET released_at=clock_timestamp()
                WHERE upload_id=%s AND owner_account_id=%s AND released_at IS NULL""",
                (target.upload_id,target.owner))
            if cur.rowcount != 1:
                raise RuntimeError("cleanup reservation changed")
        return True

def cleanup_batch(connection_factory, store, authorize_cleanup, *, limit=10, now=None,
                  resolver=resolve_creator_transfer):
    """Bounded job entry point; scheduler must be configured separately."""
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("cleanup limit must be 1 to 50")
    now = now or datetime.now(timezone.utc)
    with connection_factory() as db, db.cursor() as cur:
        cur.execute("""SELECT s.owner_account_id,s.upload_id FROM mobster_creator_multipart_session s
            JOIN mobster_creator_storage_reservation r USING(upload_id)
            WHERE r.released_at IS NULL AND s.state IN ('uploading','aborting','aborted')
            AND s.expires_at<=%s AND s.updated_at<=%s
            ORDER BY s.expires_at,s.upload_id LIMIT %s""",
            (now-timedelta(hours=24),now-timedelta(hours=24),limit))
        rows = cur.fetchall()
    result = {"cleaned":0,"deferred":0}
    for owner, upload in rows:
        try:
            cleaned = cleanup_one(connection_factory,store,owner,upload,authorize_cleanup,
                                  resolver=resolver,now=now)
        except Exception:
            # No provider secrets or signed URL errors in logs. Retain hold.
            cleaned = False
        result["cleaned" if cleaned else "deferred"] += 1
    return result
