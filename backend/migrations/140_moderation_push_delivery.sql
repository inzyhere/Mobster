-- Opaque, per-binding push jobs for newly recorded moderation notices.
-- No re-use of the ordinary social inbox actor or implicit backfill.
ALTER TABLE mobster_moderation_notice_outbox DROP CONSTRAINT mobster_moderation_notice_outbox_state_check;
ALTER TABLE mobster_moderation_notice_outbox ADD CHECK(state IN ('pending','delivered','accepted','suppressed','expired','failed'));
CREATE TABLE mobster_moderation_push_job (
 notice_id uuid NOT NULL REFERENCES mobster_moderation_notice(notice_id) ON DELETE CASCADE,
 recipient_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 binding_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT(clock_timestamp()+interval '15 minutes'),
 available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 attempts int NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
 lease_id uuid,lease_until timestamptz,
 outcome text CHECK(outcome IN ('accepted','suppressed','expired','unregistered','rejected','exhausted')),
 finished_at timestamptz,
 PRIMARY KEY(notice_id,binding_id),
 CHECK((lease_id IS NULL)=(lease_until IS NULL)),
 CHECK((outcome IS NULL)=(finished_at IS NULL)),
 CHECK(outcome IS NULL OR lease_id IS NULL)
);
REVOKE ALL ON mobster_moderation_push_job FROM PUBLIC;
CREATE INDEX mobster_moderation_push_ready ON mobster_moderation_push_job(available_at,notice_id,binding_id) WHERE outcome IS NULL;
CREATE INDEX mobster_moderation_push_pending_expiry ON mobster_moderation_push_job(expires_at) WHERE outcome IS NULL;
CREATE INDEX mobster_moderation_push_finished ON mobster_moderation_push_job(finished_at) WHERE outcome IS NOT NULL;

-- NEW is the immutable row being inserted by the trusted decision handler;
-- does not grant any cross-recipient SELECT on the RLS-protected notice table.
CREATE FUNCTION mobster_moderation_push_enqueue() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 IF NEW.read_at IS NULL THEN
   INSERT INTO mobster_moderation_push_job(notice_id,recipient_id,binding_id)
   SELECT NEW.notice_id,NEW.recipient_id,d.binding_id
   FROM mobster_push_device d JOIN fluxhub_auth_session s USING(session_id)
   JOIN fluxhub_account a ON a.account_id=s.account_id
   WHERE s.account_id=NEW.recipient_id AND s.revoked_at IS NULL AND a.account_status='active'
     AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
     AND EXISTS(SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
         AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())
   ORDER BY d.last_registered_at DESC,d.binding_id LIMIT 16
   ON CONFLICT DO NOTHING;
 END IF;
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION mobster_moderation_push_enqueue() FROM PUBLIC;
CREATE TRIGGER mobster_moderation_push_on_insert AFTER INSERT ON mobster_moderation_notice
 FOR EACH ROW EXECUTE FUNCTION mobster_moderation_push_enqueue();

CREATE FUNCTION mobster_moderation_push_cancel_read() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 IF OLD.read_at IS NULL AND NEW.read_at IS NOT NULL THEN
   UPDATE mobster_moderation_push_job SET outcome='suppressed',finished_at=clock_timestamp(),lease_id=NULL,lease_until=NULL
   WHERE notice_id=NEW.notice_id AND recipient_id=NEW.recipient_id AND outcome IS NULL;
 END IF;
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION mobster_moderation_push_cancel_read() FROM PUBLIC;
CREATE TRIGGER mobster_moderation_push_on_read AFTER UPDATE OF read_at ON mobster_moderation_notice
 FOR EACH ROW EXECUTE FUNCTION mobster_moderation_push_cancel_read();
-- No historical recipient fan-out. The worker can expire old intents.
