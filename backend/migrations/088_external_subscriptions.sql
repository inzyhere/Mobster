-- Account-owned subscriptions, not remote provider account relationships.
CREATE TABLE mobster_external_subscription (
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    creator_key text NOT NULL CHECK(length(creator_key) BETWEEN 3 AND 300),
    display_name text NOT NULL CHECK(length(display_name) BETWEEN 1 AND 100),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(account_id,creator_key)
);
CREATE INDEX mobster_external_subscription_creator ON mobster_external_subscription(creator_key,account_id);
CREATE FUNCTION mobster_external_subscription_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='DELETE' THEN PERFORM mobster_realtime_emit(OLD.account_id,'relationships');
    ELSE PERFORM mobster_realtime_emit(NEW.account_id,'relationships'); END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_external_subscription_changed AFTER INSERT OR DELETE ON mobster_external_subscription
FOR EACH ROW EXECUTE FUNCTION mobster_external_subscription_changed();
