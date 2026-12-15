-- Public-scope wakeups carry only a routing key. Subscribers never receive
-- this payload directly; the gateway re-reads viewer-authorized snapshots.
CREATE FUNCTION mobster_realtime_scope_wake(p_kind text,p_id uuid) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF p_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM mobster_realtime_producer_config WHERE singleton AND enabled
    ) THEN RETURN; END IF;
    PERFORM pg_notify('mobster_realtime_scope',p_kind||':'||p_id::text);
END;
$$;

CREATE FUNCTION mobster_realtime_discussion_wake() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        IF NEW.state='approved' THEN PERFORM mobster_realtime_scope_wake('discussion',NEW.post_id); END IF;
    ELSIF TG_OP='DELETE' THEN
        IF OLD.state='approved' THEN PERFORM mobster_realtime_scope_wake('discussion',OLD.post_id); END IF;
    ELSIF OLD.state IS DISTINCT FROM NEW.state AND (OLD.state='approved' OR NEW.state='approved') THEN
        PERFORM mobster_realtime_scope_wake('discussion',NEW.post_id);
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_discussion_wake AFTER INSERT OR UPDATE OF state OR DELETE
ON mobster_post_comment FOR EACH ROW EXECUTE FUNCTION mobster_realtime_discussion_wake();

CREATE FUNCTION mobster_realtime_discussion_like_wake() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE v_comment uuid; v_post uuid;
BEGIN
    IF TG_OP='DELETE' THEN v_comment:=OLD.comment_id; ELSE v_comment:=NEW.comment_id; END IF;
    SELECT post_id INTO v_post FROM mobster_post_comment WHERE comment_id=v_comment AND state='approved';
    PERFORM mobster_realtime_scope_wake('discussion',v_post);
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_discussion_like_wake AFTER INSERT OR DELETE
ON mobster_comment_like FOR EACH ROW EXECUTE FUNCTION mobster_realtime_discussion_like_wake();

CREATE FUNCTION mobster_realtime_public_like_wake() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        IF NEW.feedback_type='like' AND NEW.is_active THEN
            PERFORM mobster_realtime_scope_wake('discussion',NEW.content_id);
        END IF;
    ELSIF TG_OP='DELETE' THEN
        IF OLD.feedback_type='like' AND OLD.is_active THEN
            PERFORM mobster_realtime_scope_wake('discussion',OLD.content_id);
        END IF;
    ELSIF NEW.feedback_type='like' AND OLD.is_active IS DISTINCT FROM NEW.is_active THEN
        PERFORM mobster_realtime_scope_wake('discussion',NEW.content_id);
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_public_like_wake AFTER INSERT OR UPDATE OF is_active OR DELETE
ON feed_item_feedback FOR EACH ROW EXECUTE FUNCTION mobster_realtime_public_like_wake();

CREATE FUNCTION mobster_realtime_chat_wake() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        IF NEW.state='approved' THEN PERFORM mobster_realtime_scope_wake('chat',NEW.room_id); END IF;
    ELSIF TG_OP='DELETE' THEN
        IF OLD.state='approved' THEN PERFORM mobster_realtime_scope_wake('chat',OLD.room_id); END IF;
    ELSIF OLD.state IS DISTINCT FROM NEW.state AND (OLD.state='approved' OR NEW.state='approved') THEN
        PERFORM mobster_realtime_scope_wake('chat',NEW.room_id);
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_chat_wake AFTER INSERT OR UPDATE OF state OR DELETE
ON native_live_chat_message FOR EACH ROW EXECUTE FUNCTION mobster_realtime_chat_wake();

CREATE FUNCTION mobster_realtime_room_state_wake() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.room_state IS DISTINCT FROM NEW.room_state THEN
        PERFORM mobster_realtime_scope_wake('chat',NEW.room_id);
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_realtime_room_state_wake AFTER UPDATE OF room_state
ON native_live_room FOR EACH ROW EXECUTE FUNCTION mobster_realtime_room_state_wake();
-- No participant-level or moment-level Pulse NOTIFY trigger. A fixed cadence
-- authorized snapshot is intentionally separate from individual actions.
