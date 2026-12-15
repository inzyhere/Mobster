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


-- Emit only approved replies to an eligible parent author. Existing creator
-- post-comment notifications remain unchanged; avoid a second inbox item
-- when the parent author is the creator.
CREATE FUNCTION mobster_realtime_reply_notice() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_recipient uuid;
BEGIN
    IF NEW.state<>'approved' OR NEW.parent_id IS NULL THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF OLD.state='approved' THEN RETURN NULL; END IF;
    END IF;
    SELECT p.author_id INTO v_recipient
    FROM mobster_post_comment p
    JOIN social_post sp ON sp.post_id=p.post_id
    JOIN content_item ci ON ci.content_id=sp.post_id
    JOIN fluxhub_account a ON a.account_id=p.author_id AND a.account_status='active'
    JOIN fluxhub_account creator ON creator.account_id=sp.creator_account_id AND creator.account_status='active'
    JOIN fluxhub_account actor ON actor.account_id=NEW.author_id AND actor.account_status='active'
    WHERE p.comment_id=NEW.parent_id AND p.post_id=NEW.post_id
      AND p.state='approved' AND p.parent_id IS NULL
      AND p.author_id<>NEW.author_id AND p.author_id<>sp.creator_account_id
      AND sp.visibility='public' AND sp.publication_state='published'
      AND ci.visibility='public' AND ci.publication_state='published' AND ci.moderation_state='approved'
      AND ci.rights_state IN ('pending','cleared') AND ci.safety_state='clean'
      AND ci.availability_state='available' AND ci.deleted_at IS NULL
      AND (sp.post_type='text' OR (ci.rights_state='cleared' AND EXISTS (
        SELECT 1 FROM content_item asset WHERE asset.content_id=sp.attachment_content_id
          AND asset.creator_account_id=sp.creator_account_id AND asset.media_type=sp.post_type
          AND asset.source_type='catalogue_asset' AND asset.visibility='public'
          AND asset.publication_state='published' AND asset.moderation_state='approved'
          AND asset.rights_state='cleared' AND asset.safety_state IN ('clean','unscanned')
          AND asset.availability_state='available' AND asset.deleted_at IS NULL)))
      AND NOT EXISTS (SELECT 1 FROM account_block b
        WHERE (b.blocker_account_id=p.author_id AND b.blocked_account_id IN (NEW.author_id,sp.creator_account_id))
           OR (b.blocked_account_id=p.author_id AND b.blocker_account_id IN (NEW.author_id,sp.creator_account_id))
           OR (b.blocker_account_id=NEW.author_id AND b.blocked_account_id=sp.creator_account_id)
           OR (b.blocked_account_id=NEW.author_id AND b.blocker_account_id=sp.creator_account_id));
    IF v_recipient IS NOT NULL THEN
        INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,post_id)
        VALUES(gen_random_uuid(),v_recipient,NEW.author_id,'comment_reply',NEW.post_id)
        ON CONFLICT DO NOTHING;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_reply_notice
AFTER INSERT OR UPDATE OF state ON mobster_post_comment
FOR EACH ROW EXECUTE FUNCTION mobster_realtime_reply_notice();

-- Reply removal can hide an existing inbox entry. Recheck on the next read;
-- send a private invalidation to its parent author without a new notice.
CREATE FUNCTION mobster_realtime_reply_removed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_parent uuid; v_recipient uuid;
BEGIN
    IF OLD.state<>'approved' OR OLD.parent_id IS NULL THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF NEW.state='approved' THEN RETURN NULL; END IF;
    END IF;
    SELECT author_id INTO v_recipient FROM mobster_post_comment
        WHERE comment_id=OLD.parent_id AND post_id=OLD.post_id;
    IF v_recipient IS NOT NULL AND v_recipient<>OLD.author_id THEN
        PERFORM mobster_realtime_enqueue(v_recipient,'notifications');
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_reply_removed
AFTER UPDATE OF state OR DELETE ON mobster_post_comment
FOR EACH ROW EXECUTE FUNCTION mobster_realtime_reply_removed();
