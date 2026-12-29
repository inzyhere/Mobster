"""Durable, leased native push dispatch. Inbox visibility is authoritative."""
from dataclasses import dataclass
import random
import uuid
from .notification_service import _VISIBLE_INBOX
from .native_live_grants import viewer_access_enabled

MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class Job:
    notification_id: str
    binding_id: str
    recipient_id: str
    lease_id: str
    attempts: int


def claim(connection):
    lease = str(uuid.uuid4())
    with connection.cursor() as cur:
        # Recover crashed jobs, including jobs abandoned on the final attempt.
        # Bound cleanup and avoid waiting for another worker's row lock.
        cur.execute("""WITH stale AS (
            SELECT notification_id,binding_id FROM mobster_push_outbox
            WHERE outcome IS NULL AND (lease_until IS NULL OR lease_until<=clock_timestamp())
              AND (expires_at<=clock_timestamp() OR attempts>=5)
            ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED)
            UPDATE mobster_push_outbox q SET outcome=CASE WHEN q.expires_at<=clock_timestamp()
                THEN 'expired' ELSE 'exhausted' END,finished_at=clock_timestamp(),lease_id=NULL,lease_until=NULL
            FROM stale WHERE q.notification_id=stale.notification_id AND q.binding_id=stale.binding_id""")
        cur.execute("""WITH candidate AS (
            SELECT notification_id,binding_id FROM mobster_push_outbox
            WHERE outcome IS NULL AND available_at<=clock_timestamp() AND expires_at>clock_timestamp()
              AND attempts<5 AND (lease_until IS NULL OR lease_until<=clock_timestamp())
            ORDER BY available_at,notification_id,binding_id
            LIMIT 1 FOR UPDATE SKIP LOCKED)
            UPDATE mobster_push_outbox q SET lease_id=%s,lease_until=clock_timestamp()+interval '90 seconds',
                attempts=q.attempts+1
            FROM candidate c,mobster_notification n
            WHERE q.notification_id=c.notification_id AND q.binding_id=c.binding_id
                AND n.notification_id=q.notification_id
            RETURNING q.notification_id,q.binding_id,n.recipient_id,q.attempts""", (lease,))
        row = cur.fetchone()
    return Job(str(row[0]),str(row[1]),str(row[2]),lease,int(row[3])) if row else None


def authorized_token(connection, job):
    """Recheck consent, ownership, binding, lease and the shared inbox policy."""
    with connection.cursor() as cur:
        cur.execute("""SELECT d.registration_token, notice.room_id
            FROM mobster_push_outbox q
            JOIN mobster_notification notice ON notice.notification_id=q.notification_id
            JOIN mobster_push_device d ON d.binding_id=q.binding_id
            JOIN fluxhub_auth_session s ON s.session_id=d.session_id
            JOIN fluxhub_account owner ON owner.account_id=s.account_id
            WHERE q.notification_id=%s AND q.binding_id=%s AND q.lease_id=%s
              AND q.lease_until>clock_timestamp() AND q.outcome IS NULL AND q.expires_at>clock_timestamp()
              AND s.account_id=%s AND s.revoked_at IS NULL AND owner.account_status='active'
              AND EXISTS (SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
                  AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())
              AND EXISTS (SELECT 1 """ + _VISIBLE_INBOX + """
                  AND n.notification_id=q.notification_id AND n.read_at IS NULL)""",
            (job.notification_id,job.binding_id,job.lease_id,job.recipient_id,job.recipient_id))
        row = cur.fetchone()
        if not row:
            return None
        if row[1] is not None:
            from .native_live_control import camera_admissions
            if not viewer_access_enabled(str(row[1]),activation=camera_admissions(cur),cursor=cur):
                return None
    return row[0]


def retry_delay(attempts, requested=0):
    # Never retry before the provider's Retry-After, even if the job will expire.
    return max(int(requested),min(600,60*(2**max(0,attempts-1))+random.randint(0,30)))


def finish(connection, job, status, retry_after=0):
    if status in {"retry","configuration_error"}:
        outcome = "exhausted" if job.attempts>=MAX_ATTEMPTS else None
        delay = retry_delay(job.attempts, max(retry_after,300 if status=="configuration_error" else 0))
    elif status in {"accepted","suppressed","unregistered","rejected"}:
        outcome, delay = status, 0
    else:
        raise ValueError("invalid delivery status")
    with connection.cursor() as cur:
        # A late response from a reclaimed lease cannot overwrite a newer result.
        cur.execute("""UPDATE mobster_push_outbox SET outcome=%s,
            finished_at=CASE WHEN %s::text IS NULL THEN NULL ELSE clock_timestamp() END,
            available_at=CASE WHEN %s>=900 THEN GREATEST(expires_at,clock_timestamp())
                ELSE clock_timestamp()+%s*interval '1 second' END,lease_id=NULL,lease_until=NULL
            WHERE notification_id=%s AND binding_id=%s AND lease_id=%s AND outcome IS NULL
            RETURNING binding_id""",
            (outcome,outcome,min(delay,900),min(delay,900),job.notification_id,job.binding_id,job.lease_id))
        changed = cur.fetchone() is not None
        if changed and status=="unregistered":
            # The versioned binding prevents an old FCM result revoking a rotated token.
            cur.execute("DELETE FROM mobster_push_device WHERE binding_id=%s",(job.binding_id,))
    return changed


def cleanup(connection):
    with connection.cursor() as cur:
        cur.execute("""WITH old AS (SELECT notification_id,binding_id FROM mobster_push_outbox
            WHERE finished_at<clock_timestamp()-interval '7 days' ORDER BY finished_at
            LIMIT 500 FOR UPDATE SKIP LOCKED)
            DELETE FROM mobster_push_outbox q USING old
            WHERE q.notification_id=old.notification_id AND q.binding_id=old.binding_id""")
        return cur.rowcount


def process_one(connection_factory, transport):
    # No external network I/O while holding a database transaction or lease lock.
    with connection_factory() as db:
        job=claim(db)
    if job is None:
        return "idle"
    with connection_factory() as db:
        token=authorized_token(db,job)
    if token is None:
        status, delay = "suppressed", 0
    else:
        result=transport.send(token,job.notification_id,job.binding_id)
        status, delay=result.status,result.retry_after_seconds
    with connection_factory() as db:
        changed=finish(db,job,status,delay)
    return status if changed else "stale_lease"
