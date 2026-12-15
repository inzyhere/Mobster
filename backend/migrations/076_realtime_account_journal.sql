-- Account-scoped durable invalidation journal. No message bodies, actor IDs,
-- URLs, grants, emotion data, or user-generated text are replicated.
CREATE TABLE mobster_realtime_account_head (
    account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    sequence bigint NOT NULL CHECK (sequence >= 0)
);
CREATE TABLE mobster_realtime_account_event (
    account_id uuid NOT NULL REFERENCES mobster_realtime_account_head(account_id) ON DELETE CASCADE,
    sequence bigint NOT NULL CHECK (sequence > 0),
    topic text NOT NULL CHECK (topic IN ('notifications','library','relationships','profile','content','uploads','comments')),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    PRIMARY KEY (account_id, sequence)
);

-- A row lock serializes sequence assignment with commit order for each account.
-- Keep a bounded replay window; older clients must invalidate and resnapshot.
CREATE FUNCTION mobster_realtime_emit(p_account uuid, p_topic text) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE v_sequence bigint;
BEGIN
    IF p_account IS NULL OR NOT EXISTS (
        SELECT 1 FROM fluxhub_account WHERE account_id=p_account AND account_status='active'
    ) THEN RETURN; END IF;
    INSERT INTO mobster_realtime_account_head(account_id, sequence)
        VALUES (p_account, 1)
        ON CONFLICT(account_id) DO UPDATE SET sequence=mobster_realtime_account_head.sequence+1
        RETURNING sequence INTO v_sequence;
    INSERT INTO mobster_realtime_account_event(account_id,sequence,topic)
        VALUES (p_account,v_sequence,p_topic);
    DELETE FROM mobster_realtime_account_event
        WHERE account_id=p_account AND sequence<=v_sequence-256;
    -- NOTIFY is delivered after commit; it is only a wakeup hint, not the ledger.
    PERFORM pg_notify('mobster_realtime_account',p_account::text);
END;
$$;

CREATE FUNCTION mobster_realtime_notification_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM mobster_realtime_emit(NEW.recipient_id,'notifications');
    ELSIF NEW.read_at IS DISTINCT FROM OLD.read_at OR
          NEW.dismissed_at IS DISTINCT FROM OLD.dismissed_at THEN
        PERFORM mobster_realtime_emit(NEW.recipient_id,'notifications');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_realtime_notification_changed
AFTER INSERT OR UPDATE OF read_at,dismissed_at ON mobster_notification
FOR EACH ROW EXECUTE FUNCTION mobster_realtime_notification_changed();

-- Owner-only content invalidation includes asynchronous moderation/publication
-- and withdrawal. No broad follower fan-out inside a publishing transaction.
CREATE FUNCTION mobster_realtime_content_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM mobster_realtime_emit(NEW.creator_account_id,'content');
    ELSIF NEW.publication_state IS DISTINCT FROM OLD.publication_state OR
          NEW.moderation_state IS DISTINCT FROM OLD.moderation_state OR
          NEW.rights_state IS DISTINCT FROM OLD.rights_state OR
          NEW.safety_state IS DISTINCT FROM OLD.safety_state OR
          NEW.availability_state IS DISTINCT FROM OLD.availability_state OR
          NEW.visibility IS DISTINCT FROM OLD.visibility OR
          NEW.deleted_at IS DISTINCT FROM OLD.deleted_at THEN
        PERFORM mobster_realtime_emit(NEW.creator_account_id,'content');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_realtime_content_changed
AFTER INSERT OR UPDATE OF publication_state,moderation_state,rights_state,safety_state,availability_state,visibility,deleted_at
ON content_item FOR EACH ROW EXECUTE FUNCTION mobster_realtime_content_changed();
