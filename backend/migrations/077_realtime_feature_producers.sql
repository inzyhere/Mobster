-- Transactional invalidation staging for additional producers. Fan-out
-- does not acquire journal-head locks in the business transaction.
CREATE TABLE mobster_realtime_producer_config (
    singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
    enabled boolean NOT NULL DEFAULT false
);
INSERT INTO mobster_realtime_producer_config(singleton) VALUES (true);
CREATE TABLE mobster_realtime_pending (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    topic text NOT NULL CHECK(topic IN ('notifications','library','relationships','profile','content','uploads','comments')),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp()
);

CREATE FUNCTION mobster_realtime_enqueue(p_account uuid,p_topic text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF p_account IS NULL OR NOT EXISTS (
        SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled
    ) OR NOT EXISTS (
        SELECT 1 FROM fluxhub_account WHERE account_id=p_account AND account_status='active'
    ) THEN RETURN; END IF;
    INSERT INTO mobster_realtime_pending(account_id,topic) VALUES(p_account,p_topic);
    PERFORM pg_notify('mobster_realtime_pending','ready');
END;
$$;

-- Reaction changes: private actor state and public like count changes.
-- Dislikes and not-interested preferences never create creator notifications.
CREATE FUNCTION mobster_realtime_feedback_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_actor uuid; v_content uuid; v_kind text; v_before boolean; v_after boolean; v_creator uuid;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled) THEN RETURN NULL; END IF;
    IF TG_OP='INSERT' THEN
        v_actor:=NEW.account_id; v_content:=NEW.content_id; v_kind:=NEW.feedback_type;
        v_before:=false; v_after:=NEW.is_active;
    ELSIF TG_OP='DELETE' THEN
        v_actor:=OLD.account_id; v_content:=OLD.content_id; v_kind:=OLD.feedback_type;
        v_before:=OLD.is_active; v_after:=false;
    ELSE
        v_actor:=NEW.account_id; v_content:=NEW.content_id; v_kind:=NEW.feedback_type;
        v_before:=OLD.is_active; v_after:=NEW.is_active;
    END IF;
    IF v_kind NOT IN ('like','dislike','not_interested','save') OR v_before IS NOT DISTINCT FROM v_after
    THEN RETURN NULL; END IF;
    PERFORM mobster_realtime_enqueue(v_actor,'library');
    IF v_kind='like' THEN
        SELECT c.creator_account_id INTO v_creator FROM content_item c
        WHERE c.content_id=v_content AND c.source_type IN ('social_post','catalogue_asset')
          AND c.visibility='public' AND c.publication_state='published' AND c.moderation_state='approved'
          AND c.deleted_at IS NULL AND c.rights_state IN ('pending','cleared')
          AND c.safety_state IN ('clean','unscanned') AND c.availability_state='available'
          AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
              (b.blocker_account_id=v_actor AND b.blocked_account_id=c.creator_account_id) OR
              (b.blocker_account_id=c.creator_account_id AND b.blocked_account_id=v_actor));
        IF v_creator IS DISTINCT FROM v_actor THEN
            PERFORM mobster_realtime_enqueue(v_creator,'content');
            -- An unlike may hide a previously emitted inbox item.
            IF NOT v_after THEN PERFORM mobster_realtime_enqueue(v_creator,'notifications'); END IF;
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_feedback_changed AFTER INSERT OR UPDATE OF is_active OR DELETE
ON feed_item_feedback FOR EACH ROW EXECUTE FUNCTION mobster_realtime_feedback_changed();

CREATE FUNCTION mobster_realtime_follow_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_follower uuid; v_followed uuid;
BEGIN
    IF TG_OP='INSERT' THEN
        v_follower:=NEW.follower_account_id; v_followed:=NEW.followed_account_id;
    ELSE
        v_follower:=OLD.follower_account_id; v_followed:=OLD.followed_account_id;
    END IF;
    PERFORM mobster_realtime_enqueue(v_follower,'relationships');
    -- A block can also remove a follow. Do not emit a block-specific signal.
    PERFORM mobster_realtime_enqueue(v_followed,'relationships');
    IF TG_OP='DELETE' THEN PERFORM mobster_realtime_enqueue(v_followed,'notifications'); END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_follow_changed AFTER INSERT OR DELETE ON account_follow
FOR EACH ROW EXECUTE FUNCTION mobster_realtime_follow_changed();

CREATE FUNCTION mobster_realtime_comment_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_author uuid; v_post uuid; v_parent uuid; v_before boolean; v_after boolean;
        v_creator uuid; v_parent_author uuid;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled) THEN RETURN NULL; END IF;
    IF TG_OP='INSERT' THEN
        v_author:=NEW.author_id; v_post:=NEW.post_id; v_parent:=NEW.parent_id;
        v_before:=false; v_after:=NEW.state='approved';
    ELSIF TG_OP='DELETE' THEN
        v_author:=OLD.author_id; v_post:=OLD.post_id; v_parent:=OLD.parent_id;
        v_before:=OLD.state='approved'; v_after:=false;
    ELSE
        IF OLD.state IS NOT DISTINCT FROM NEW.state THEN RETURN NULL; END IF;
        v_author:=NEW.author_id; v_post:=NEW.post_id; v_parent:=NEW.parent_id;
        v_before:=OLD.state='approved'; v_after:=NEW.state='approved';
    END IF;
    PERFORM mobster_realtime_enqueue(v_author,'comments');
    -- Pending/removed submissions are private. Only visibility transitions
    -- notify other authorized native-content participants.
    IF v_before IS NOT DISTINCT FROM v_after THEN RETURN NULL; END IF;
    SELECT c.creator_account_id INTO v_creator FROM content_item c
    WHERE c.content_id=v_post AND c.source_type IN ('social_post','catalogue_asset')
      AND c.visibility='public' AND c.publication_state='published' AND c.moderation_state='approved'
      AND c.deleted_at IS NULL AND c.rights_state IN ('pending','cleared')
      AND c.safety_state IN ('clean','unscanned') AND c.availability_state='available'
      AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
          (b.blocker_account_id=v_author AND b.blocked_account_id=c.creator_account_id) OR
          (b.blocker_account_id=c.creator_account_id AND b.blocked_account_id=v_author));
    IF v_creator IS NULL THEN RETURN NULL; END IF;
    IF v_creator<>v_author THEN
        PERFORM mobster_realtime_enqueue(v_creator,'comments');
        IF NOT v_after THEN PERFORM mobster_realtime_enqueue(v_creator,'notifications'); END IF;
    END IF;
    SELECT p.author_id INTO v_parent_author FROM mobster_post_comment p
    WHERE p.comment_id=v_parent AND p.post_id=v_post AND p.state='approved'
      AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
          (b.blocker_account_id=v_author AND b.blocked_account_id=p.author_id) OR
          (b.blocker_account_id=p.author_id AND b.blocked_account_id=v_author) OR
          (b.blocker_account_id=v_creator AND b.blocked_account_id=p.author_id) OR
          (b.blocker_account_id=p.author_id AND b.blocked_account_id=v_creator));
    IF v_parent_author<>v_author AND v_parent_author<>v_creator THEN
        PERFORM mobster_realtime_enqueue(v_parent_author,'comments');
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_comment_changed AFTER INSERT OR UPDATE OF state OR DELETE
ON mobster_post_comment FOR EACH ROW EXECUTE FUNCTION mobster_realtime_comment_changed();

CREATE FUNCTION mobster_realtime_comment_like_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='DELETE' THEN PERFORM mobster_realtime_enqueue(OLD.account_id,'comments');
    ELSE PERFORM mobster_realtime_enqueue(NEW.account_id,'comments'); END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_comment_like_changed AFTER INSERT OR DELETE
ON mobster_comment_like FOR EACH ROW EXECUTE FUNCTION mobster_realtime_comment_like_changed();

CREATE FUNCTION mobster_realtime_upload_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM mobster_realtime_enqueue(NEW.creator_account_id,'uploads');
    ELSIF OLD.state IS DISTINCT FROM NEW.state OR OLD.failure_code IS DISTINCT FROM NEW.failure_code
       OR OLD.content_id IS DISTINCT FROM NEW.content_id THEN
        PERFORM mobster_realtime_enqueue(NEW.creator_account_id,'uploads');
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_upload_changed AFTER INSERT OR UPDATE OF state,failure_code,content_id
ON fluxhub_upload_session FOR EACH ROW EXECUTE FUNCTION mobster_realtime_upload_changed();

CREATE FUNCTION mobster_realtime_byos_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_owner uuid;
BEGIN
    IF TG_OP='UPDATE' THEN
        IF NEW.state IS NOT DISTINCT FROM OLD.state AND NEW.failure_code IS NOT DISTINCT FROM OLD.failure_code
            AND NEW.content_id IS NOT DISTINCT FROM OLD.content_id THEN RETURN NULL; END IF;
    END IF;
    SELECT owner_account_id INTO v_owner FROM mobster_creator_multipart_session WHERE upload_id=NEW.upload_id;
    PERFORM mobster_realtime_enqueue(v_owner,'uploads');
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_byos_changed AFTER INSERT OR UPDATE OF state,failure_code,content_id
ON mobster_creator_upload_publication FOR EACH ROW EXECUTE FUNCTION mobster_realtime_byos_changed();

CREATE FUNCTION mobster_realtime_avatar_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='DELETE' THEN PERFORM mobster_realtime_enqueue(OLD.account_id,'profile');
    ELSIF TG_OP='INSERT' THEN PERFORM mobster_realtime_enqueue(NEW.account_id,'profile');
    ELSIF NEW.asset_id IS DISTINCT FROM OLD.asset_id THEN PERFORM mobster_realtime_enqueue(NEW.account_id,'profile');
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_avatar_changed AFTER INSERT OR UPDATE OF asset_id OR DELETE
ON mobster_profile_avatar FOR EACH ROW EXECUTE FUNCTION mobster_realtime_avatar_changed();
