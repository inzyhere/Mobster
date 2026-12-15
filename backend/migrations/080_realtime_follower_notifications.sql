-- Replies use the existing deduplicated inbox. Follower delivery is a
-- bounded background invalidation, not synchronous fan-out or push spam.
ALTER TABLE mobster_notification DROP CONSTRAINT mobster_notification_kind_check,
 ADD CONSTRAINT mobster_notification_kind_check CHECK (
    (kind='new_follower' AND post_id IS NULL) OR
    (kind IN ('post_like','post_comment','comment_reply') AND post_id IS NOT NULL)
 );

CREATE TABLE mobster_realtime_follower_pending (
    content_id uuid PRIMARY KEY REFERENCES content_item(content_id) ON DELETE CASCADE,
    generation bigint NOT NULL DEFAULT 1 CHECK(generation>0),
    after_account uuid,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX mobster_realtime_follower_pending_order ON mobster_realtime_follower_pending(updated_at,content_id);

CREATE FUNCTION mobster_realtime_queue_follower_content() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled)
       OR NEW.source_type NOT IN ('social_post','catalogue_asset') THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF ROW(OLD.publication_state,OLD.visibility,OLD.moderation_state,OLD.rights_state,
               OLD.safety_state,OLD.availability_state,OLD.deleted_at)
           IS NOT DISTINCT FROM
           ROW(NEW.publication_state,NEW.visibility,NEW.moderation_state,NEW.rights_state,
               NEW.safety_state,NEW.availability_state,NEW.deleted_at) THEN RETURN NULL; END IF;
        IF NOT (OLD.publication_state='published' AND OLD.visibility='public'
                AND OLD.moderation_state='approved' AND OLD.rights_state IN ('pending','cleared')
                AND OLD.safety_state IN ('clean','unscanned') AND OLD.availability_state='available'
                AND OLD.deleted_at IS NULL)
           AND NOT (NEW.publication_state='published' AND NEW.visibility='public'
                AND NEW.moderation_state='approved' AND NEW.rights_state IN ('pending','cleared')
                AND NEW.safety_state IN ('clean','unscanned') AND NEW.availability_state='available'
                AND NEW.deleted_at IS NULL) THEN RETURN NULL; END IF;
    ELSIF NOT (NEW.publication_state='published' AND NEW.visibility='public'
                AND NEW.moderation_state='approved' AND NEW.rights_state IN ('pending','cleared')
                AND NEW.safety_state IN ('clean','unscanned') AND NEW.availability_state='available'
                AND NEW.deleted_at IS NULL) THEN RETURN NULL;
    END IF;
    INSERT INTO mobster_realtime_follower_pending(content_id) VALUES(NEW.content_id)
    ON CONFLICT(content_id) DO UPDATE SET generation=mobster_realtime_follower_pending.generation+1,
        after_account=NULL,updated_at=clock_timestamp();
    PERFORM pg_notify('mobster_realtime_pending','ready');
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_queue_follower_content
AFTER INSERT OR UPDATE OF publication_state,visibility,moderation_state,rights_state,safety_state,availability_state,deleted_at
ON content_item FOR EACH ROW EXECUTE FUNCTION mobster_realtime_queue_follower_content();
