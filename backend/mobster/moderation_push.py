"""Bounded background queue for opaque moderation-only notification hints.

No notice text, policy, subject, report, case or actor passes to FCM.
A fresh native session and exact current binding must authorize client display.
"""
from .push_outbox import Job,MAX_ATTEMPTS,retry_delay
import uuid


def _job_sql(query,status_lane):
    # Fixed internal enum; no request-controlled table/column names.
    return query.replace('mobster_moderation_push_job','mobster_status_push_job').replace('notice_id','event_id') if status_lane else query


def claim(db,status_lane=False):
    lease=str(uuid.uuid4())
    with db.cursor() as c:
        c.execute(_job_sql("""WITH stale AS (
          SELECT notice_id,binding_id FROM mobster_moderation_push_job WHERE outcome IS NULL
          AND (lease_until IS NULL OR lease_until<=clock_timestamp())
          AND (expires_at<=clock_timestamp() OR attempts>=5)
          ORDER BY expires_at LIMIT 32 FOR UPDATE SKIP LOCKED)
          UPDATE mobster_moderation_push_job j SET outcome=CASE WHEN j.expires_at<=clock_timestamp()
           THEN 'expired' ELSE 'exhausted' END,finished_at=clock_timestamp(),lease_id=NULL,lease_until=NULL
          FROM stale s WHERE j.notice_id=s.notice_id AND j.binding_id=s.binding_id""",status_lane))
        c.execute(_job_sql("""WITH candidate AS (
         SELECT notice_id,binding_id FROM mobster_moderation_push_job WHERE outcome IS NULL
         AND available_at<=clock_timestamp() AND expires_at>clock_timestamp() AND attempts<5
         AND (lease_until IS NULL OR lease_until<=clock_timestamp())
         ORDER BY available_at,notice_id,binding_id LIMIT 1 FOR UPDATE SKIP LOCKED)
         UPDATE mobster_moderation_push_job j SET lease_id=%s,lease_until=clock_timestamp()+interval '90 seconds',attempts=j.attempts+1
         FROM candidate c WHERE j.notice_id=c.notice_id AND j.binding_id=c.binding_id
         RETURNING j.notice_id,j.binding_id,j.recipient_id,j.attempts""",status_lane),(lease,))
        row=c.fetchone()
    return Job(str(row[0]),str(row[1]),str(row[2]),lease,int(row[3])) if row else None


def authorized_token(db,job,status_lane=False):
    with db.cursor() as c:
        # Job identity is copied from the immutable notice insert; read trigger
        # suppresses pending jobs. No query against another user's RLS notice.
        c.execute(_job_sql("""SELECT d.registration_token FROM mobster_moderation_push_job j
          JOIN mobster_push_device d ON d.binding_id=j.binding_id
          JOIN fluxhub_auth_session s ON s.session_id=d.session_id AND s.account_id=j.recipient_id
          JOIN fluxhub_account a ON a.account_id=s.account_id AND a.account_status='active'
          WHERE j.notice_id=%s AND j.binding_id=%s AND j.lease_id=%s AND j.recipient_id=%s
          AND j.lease_until>clock_timestamp() AND j.expires_at>clock_timestamp() AND j.outcome IS NULL
          AND s.revoked_at IS NULL AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
          AND EXISTS(SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
           AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())""",status_lane),
          (job.notification_id,job.binding_id,job.lease_id,job.recipient_id))
        row=c.fetchone()
    return row[0] if row else None


def finish(db,job,status,retry_after=0,status_lane=False):
    if status in ('retry','configuration_error'):
        outcome='exhausted' if job.attempts>=MAX_ATTEMPTS else None
        delay=min(900,retry_delay(job.attempts,max(retry_after,300 if status=='configuration_error' else 0)))
    elif status in ('accepted','suppressed','unregistered','rejected'):
        outcome,delay=status,0
    else:raise ValueError('invalid moderation push result')
    with db.cursor() as c:
        c.execute(_job_sql("""UPDATE mobster_moderation_push_job SET outcome=%s,
         finished_at=CASE WHEN %s::text IS NULL THEN NULL ELSE clock_timestamp() END,
         available_at=CASE WHEN %s>=900 THEN greatest(expires_at,clock_timestamp())
          ELSE clock_timestamp()+%s*interval '1 second' END,lease_id=NULL,lease_until=NULL
         WHERE notice_id=%s AND binding_id=%s AND recipient_id=%s AND lease_id=%s AND outcome IS NULL
         RETURNING binding_id""",status_lane),(outcome,outcome,delay,delay,job.notification_id,job.binding_id,job.recipient_id,job.lease_id))
        changed=c.fetchone() is not None
        if changed and status=='unregistered':
            c.execute('DELETE FROM mobster_push_device WHERE binding_id=%s',(job.binding_id,))
    return changed


def reconcile(db):
    """Record provider acceptance, not device receipt. Bounded, no backfill."""
    with db.cursor() as c:
        c.execute("""WITH sample AS MATERIALIZED (
         SELECT q.notice_id FROM mobster_moderation_notice_outbox q WHERE q.state='pending'
         ORDER BY q.created_at LIMIT 32 FOR UPDATE SKIP LOCKED),
         candidates AS (SELECT s.notice_id FROM sample s WHERE NOT EXISTS(
          SELECT 1 FROM mobster_moderation_push_job j WHERE j.notice_id=s.notice_id AND j.outcome IS NULL))
         UPDATE mobster_moderation_notice_outbox q SET state=CASE
         WHEN EXISTS(SELECT 1 FROM mobster_moderation_push_job j WHERE j.notice_id=q.notice_id AND j.outcome='accepted') THEN 'accepted'
         WHEN EXISTS(SELECT 1 FROM mobster_moderation_push_job j WHERE j.notice_id=q.notice_id AND j.outcome IN ('rejected','unregistered','exhausted')) THEN 'failed'
         WHEN EXISTS(SELECT 1 FROM mobster_moderation_push_job j WHERE j.notice_id=q.notice_id AND j.outcome='expired')
           OR q.created_at<clock_timestamp()-interval '15 minutes' THEN 'expired'
         ELSE 'suppressed' END FROM candidates c WHERE q.notice_id=c.notice_id""")
        c.execute("""WITH old AS (SELECT notice_id,binding_id FROM mobster_moderation_push_job
         WHERE finished_at<clock_timestamp()-interval '7 days'
         ORDER BY finished_at LIMIT 100 FOR UPDATE SKIP LOCKED)
         DELETE FROM mobster_moderation_push_job j USING old WHERE j.notice_id=old.notice_id AND j.binding_id=old.binding_id
         AND EXISTS(SELECT 1 FROM mobster_moderation_notice_outbox q WHERE q.notice_id=j.notice_id AND q.state<>'pending')""")


def process_one(connect,transport,status_lane=False):
    with connect() as db:
        job=claim(db,status_lane=True) if status_lane else claim(db)
    if job is None:
        return 'idle'
    with connect() as db:
        token=authorized_token(db,job,status_lane=True) if status_lane else authorized_token(db,job)
    if token is None:status,delay='suppressed',0
    else:
        result=(transport.send_status(token,job.notification_id,job.binding_id) if status_lane else transport.send_moderation(token,job.notification_id,job.binding_id))
        status,delay=result.status,result.retry_after_seconds
    with connect() as db:
        changed=finish(db,job,status,delay,status_lane=True) if status_lane else finish(db,job,status,delay)
    return status if changed else 'stale_lease'
