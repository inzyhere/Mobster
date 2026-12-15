-- Notification categories are always enabled. Android owns device alert permission.
-- Preserve the legacy table for migration compatibility, but stop consulting it.
DROP TRIGGER mobster_push_cancel_preference ON mobster_notification_preference;
DROP TRIGGER mobster_notification_preference_changed ON mobster_notification_preference;
ALTER TABLE mobster_notification_preference ALTER COLUMN push_enabled SET DEFAULT true;
UPDATE mobster_notification_preference SET likes=true,comments=true,replies=true,followers=true,comment_likes=true,push_enabled=true
WHERE NOT (likes AND comments AND replies AND followers AND comment_likes AND push_enabled);

CREATE OR REPLACE FUNCTION mobster_push_queue_notice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.dismissed_at IS NOT NULL OR NEW.read_at IS NOT NULL THEN RETURN NULL; END IF;
    INSERT INTO mobster_push_outbox(notification_id,binding_id)
    SELECT NEW.notification_id,d.binding_id
    FROM mobster_push_device d
    JOIN fluxhub_auth_session s ON s.session_id=d.session_id
    JOIN fluxhub_account owner ON owner.account_id=s.account_id AND owner.account_status='active'
    WHERE s.account_id=NEW.recipient_id AND s.revoked_at IS NULL
      AND EXISTS (SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
          AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())
    ON CONFLICT DO NOTHING;
    RETURN NULL;
END;
$$;
