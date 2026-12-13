"""Read persisted multipart identity without trusting client-supplied targets.

Creation, transactional reservations and recovery/cleanup jobs must be wired
before this becomes an upload API. Reads never grant access to other owners.
"""
from .creator_cloud_onboarding import CloudConsentError, _owner
from .creator_multipart import MultipartTarget


def load_multipart_target(connection, owner, upload_id, *, lock=False):
    owner, upload_id = _owner(owner), _owner(upload_id)
    with connection.cursor() as cur:
        cur.execute("""SELECT s.connection_id,s.provider,s.provider_subject,
                       s.bucket_name,s.provider_upload_id,s.size_bytes,s.part_size,
                       s.state,s.expires_at,s.provider_bucket_id
            FROM mobster_creator_multipart_session s
            JOIN mobster_creator_cloud_connection c
                ON c.connection_id=s.connection_id AND c.owner_account_id=s.owner_account_id
            JOIN mobster_creator_storage_reservation r ON r.upload_id=s.upload_id
                AND r.owner_account_id=s.owner_account_id AND r.connection_id=s.connection_id
                AND r.provider=s.provider AND r.provider_subject=s.provider_subject
                AND r.size_bytes=s.size_bytes
            JOIN fluxhub_account a ON a.account_id=s.owner_account_id
            WHERE s.owner_account_id=%s AND s.upload_id=%s
              AND c.provider=s.provider AND c.provider_subject=s.provider_subject
              AND c.state='authorized' AND a.account_status='active'
              AND (r.released_at IS NULL OR s.state IN ('completed','aborted'))"""
            + (" FOR UPDATE OF s" if lock else ""), (owner,upload_id))
        row = cur.fetchone()
    if not row:
        raise CloudConsentError("multipart session unavailable")
    target = MultipartTarget(owner,str(row[0]),upload_id,row[1],row[3],
                             row[4],int(row[5]),int(row[6]))
    return target, row[2], row[7], row[8], row[9]
