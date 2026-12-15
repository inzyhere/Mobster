-- Queue newly inserted inbox rows only. No existing-notification backfill.
-- A binding ID identifies a particular registration version. Do not cascade
-- its replacement onto older jobs: the dispatcher must discard stale bindings.
CREATE TABLE mobster_push_outbox (
    notification_id uuid NOT NULL REFERENCES mobster_notification(notification_id) ON DELETE CASCADE,
    binding_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp()+interval '15 minutes'),
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    lease_id uuid,
    lease_until timestamptz,
    outcome text CHECK (outcome IN ('accepted','expired','suppressed','unregistered','rejected','exhausted')),
    finished_at timestamptz,
    PRIMARY KEY (notification_id,binding_id),
    CHECK ((lease_id IS NULL)=(lease_until IS NULL)),
    CHECK ((outcome IS NULL)=(finished_at IS NULL)),
    CHECK (outcome IS NULL OR lease_id IS NULL)
);
CREATE INDEX mobster_push_outbox_ready_idx ON mobster_push_outbox(available_at,notification_id,binding_id)
    WHERE outcome IS NULL;
CREATE INDEX mobster_push_outbox_expiry_idx ON mobster_push_outbox(expires_at)
    WHERE outcome IS NULL;
CREATE INDEX mobster_push_outbox_finished_idx ON mobster_push_outbox(finished_at)
    WHERE outcome IS NOT NULL;

CREATE FUNCTION mobster_push_queue_notice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.dismissed_at IS NOT NULL OR NEW.read_at IS NOT NULL THEN RETURN NULL; END IF;
    INSERT INTO mobster_push_outbox(notification_id,binding_id)
    SELECT NEW.notification_id,d.binding_id
    FROM mobster_push_device d
    JOIN fluxhub_auth_session s ON s.session_id=d.session_id
    JOIN mobster_notification_preference p ON p.account_id=s.account_id
    JOIN fluxhub_account owner ON owner.account_id=s.account_id AND owner.account_status='active'
    WHERE s.account_id=NEW.recipient_id AND s.revoked_at IS NULL AND p.push_enabled
      AND CASE NEW.kind WHEN 'post_like' THEN p.likes WHEN 'post_comment' THEN p.comments
           WHEN 'comment_reply' THEN p.replies WHEN 'new_follower' THEN p.followers ELSE false END
      AND EXISTS (SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
          AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())
    ON CONFLICT DO NOTHING;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_push_queue_notice AFTER INSERT ON mobster_notification
FOR EACH ROW EXECUTE FUNCTION mobster_push_queue_notice();

-- Opt-out is also destructive for outstanding jobs, so re-enabling does not
-- resurrect old activity. Already-in-flight FCM messages cannot be recalled.
CREATE FUNCTION mobster_push_cancel_preference() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT NEW.push_enabled OR NOT NEW.likes OR NOT NEW.comments OR NOT NEW.replies OR NOT NEW.followers THEN
        UPDATE mobster_push_outbox q SET outcome='suppressed',finished_at=clock_timestamp(),
            lease_id=NULL,lease_until=NULL
        FROM mobster_notification n
        WHERE q.notification_id=n.notification_id AND n.recipient_id=NEW.account_id AND q.outcome IS NULL
          AND (NOT NEW.push_enabled OR NOT CASE n.kind WHEN 'post_like' THEN NEW.likes
               WHEN 'post_comment' THEN NEW.comments WHEN 'comment_reply' THEN NEW.replies
               WHEN 'new_follower' THEN NEW.followers ELSE false END);
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_push_cancel_preference AFTER UPDATE ON mobster_notification_preference
FOR EACH ROW EXECUTE FUNCTION mobster_push_cancel_preference();
