-- Account-owned delivery preferences. Existing inbox behavior is preserved
-- until the user changes a category. Background push is opt-in and is not
-- activated by this migration.
CREATE TABLE mobster_notification_preference (
    account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    likes boolean NOT NULL DEFAULT true,
    comments boolean NOT NULL DEFAULT true,
    replies boolean NOT NULL DEFAULT true,
    followers boolean NOT NULL DEFAULT true,
    push_enabled boolean NOT NULL DEFAULT false
);

CREATE FUNCTION mobster_notification_preference_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM mobster_realtime_emit(NEW.account_id,'notifications');
    ELSIF ROW(NEW.likes,NEW.comments,NEW.replies,NEW.followers,NEW.push_enabled)
       IS DISTINCT FROM ROW(OLD.likes,OLD.comments,OLD.replies,OLD.followers,OLD.push_enabled) THEN
        PERFORM mobster_realtime_emit(NEW.account_id,'notifications');
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_notification_preference_changed
AFTER INSERT OR UPDATE ON mobster_notification_preference
FOR EACH ROW EXECUTE FUNCTION mobster_notification_preference_changed();
