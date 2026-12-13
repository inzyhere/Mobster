"""Transactional creator storage reservation boundary.

Only a trusted provider verifier may construct CapacityEvidence. No existing
provider adapter can yet produce this evidence, so no HTTP route calls reserve.
Caller commits the reservation before any remote multipart creation. A remote
failure does not release the reservation until cleanup is independently confirmed.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .creator_cloud_onboarding import CloudConsentError, _owner, effective_upload_limit


@dataclass(frozen=True)
class CapacityEvidence:
    owner: str
    connection_id: str
    provider: str
    provider_subject: str
    available_bytes: int
    provider_file_limit: int
    processing_limit: int
    platform_limit: int
    observed_at: datetime
    delivery_verified: bool = False
    spending_control_verified: bool = False


def reserve_creator_capacity(connection, owner, upload_id, size_bytes, evidence, *, now=None):
    """Hold capacity across all Mobster links to the same provider account.

    Transactional; caller must commit before initiating any provider upload.
    The snapshot and booleans are internal verifier outputs, never client fields.
    """
    owner, upload_id = _owner(owner), _owner(upload_id)
    now = now or datetime.now(timezone.utc)
    if not isinstance(evidence, CapacityEvidence) or _owner(evidence.owner) != owner:
        raise CloudConsentError("verified capacity unavailable")
    connection_id = _owner(evidence.connection_id)
    if (evidence.provider not in {"backblaze_b2", "cloudflare_r2"}
            or not isinstance(evidence.provider_subject, str)
            or not 1 <= len(evidence.provider_subject) <= 512
            or not isinstance(evidence.observed_at, datetime)
            or evidence.observed_at.tzinfo is None
            or not timedelta(0) <= now-evidence.observed_at <= timedelta(seconds=60)
            or type(size_bytes) is not int or size_bytes < 1):
        raise CloudConsentError("verified capacity unavailable")
    if effective_upload_limit(available_bytes=evidence.available_bytes, reserved_bytes=0,
            file_limit=evidence.provider_file_limit, processing_limit=evidence.processing_limit,
            platform_limit=evidence.platform_limit, delivery_verified=evidence.delivery_verified,
            spending_control_verified=evidence.spending_control_verified) < size_bytes:
        raise CloudConsentError("verified upload capacity unavailable")
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    ("mobster:creator-capacity:" + evidence.provider + ":" + evidence.provider_subject,))
        cur.execute("""SELECT c.connection_id FROM mobster_creator_cloud_connection c
            JOIN fluxhub_account a ON a.account_id=c.owner_account_id
            WHERE c.connection_id=%s AND c.owner_account_id=%s AND c.provider=%s
              AND c.provider_subject=%s AND c.state='authorized' AND a.account_status='active'
            FOR UPDATE OF c""",
            (connection_id,owner,evidence.provider,evidence.provider_subject))
        if cur.fetchone() is None:
            raise CloudConsentError("cloud connection unavailable")
        cur.execute("""SELECT owner_account_id,connection_id,provider,provider_subject,size_bytes,released_at
            FROM mobster_creator_storage_reservation WHERE upload_id=%s""", (upload_id,))
        prior = cur.fetchone()
        if prior is not None:
            if (str(prior[0]),str(prior[1]),prior[2],prior[3],int(prior[4]),prior[5]) != (
                    owner,connection_id,evidence.provider,evidence.provider_subject,size_bytes,None):
                raise CloudConsentError("upload reservation conflicts")
            return False
        cur.execute("""SELECT COALESCE(sum(size_bytes),0) FROM mobster_creator_storage_reservation
            WHERE provider=%s AND provider_subject=%s AND released_at IS NULL""",
            (evidence.provider,evidence.provider_subject))
        held = int(cur.fetchone()[0])
        limit = effective_upload_limit(available_bytes=evidence.available_bytes, reserved_bytes=held,
            file_limit=evidence.provider_file_limit, processing_limit=evidence.processing_limit,
            platform_limit=evidence.platform_limit, delivery_verified=evidence.delivery_verified,
            spending_control_verified=evidence.spending_control_verified)
        if size_bytes > limit:
            raise CloudConsentError("verified upload capacity unavailable")
        cur.execute("""INSERT INTO mobster_creator_storage_reservation
            (upload_id,owner_account_id,connection_id,provider,provider_subject,size_bytes)
            VALUES (%s,%s,%s,%s,%s,%s)""",
            (upload_id,owner,connection_id,evidence.provider,evidence.provider_subject,size_bytes))
        return True
