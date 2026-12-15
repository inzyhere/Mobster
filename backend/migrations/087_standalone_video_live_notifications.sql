-- Public standalone videos and trusted native live starts. No history backfill.
-- A room has a separate identity because the same video may host several rooms.
ALTER TABLE mobster_notification ADD COLUMN room_id uuid REFERENCES native_live_room(room_id) ON DELETE CASCADE;
ALTER TABLE mobster_notification DROP CONSTRAINT mobster_notification_kind_check,
 ADD CONSTRAINT mobster_notification_kind_check CHECK (
    (kind='new_follower' AND post_id IS NULL AND comment_id IS NULL AND room_id IS NULL)
    OR (kind IN ('post_like','post_comment','comment_reply','creator_publication') AND post_id IS NOT NULL AND comment_id IS NULL AND room_id IS NULL)
    OR (kind='comment_like' AND post_id IS NULL AND comment_id IS NOT NULL AND room_id IS NULL)
    OR (kind='creator_live' AND post_id IS NULL AND comment_id IS NULL AND room_id IS NOT NULL));
DROP INDEX mobster_notification_follower_unique;
CREATE UNIQUE INDEX mobster_notification_follower_unique
    ON mobster_notification(recipient_id,actor_id,kind) WHERE post_id IS NULL AND comment_id IS NULL AND room_id IS NULL;
CREATE UNIQUE INDEX mobster_notification_live_unique
    ON mobster_notification(recipient_id,actor_id,kind,room_id) WHERE room_id IS NOT NULL;

CREATE OR REPLACE FUNCTION mobster_publication_notice_visible(p_post uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
    SELECT 1 FROM content_item c
    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
    LEFT JOIN social_post sp ON sp.post_id=c.content_id
    JOIN account_follow f ON f.followed_account_id=c.creator_account_id AND f.follower_account_id=p_recipient
    JOIN fluxhub_account viewer ON viewer.account_id=p_recipient AND viewer.account_status='active'
    WHERE c.content_id=p_post AND c.creator_account_id=p_actor AND (c.source_type<>'catalogue_asset' OR (c.media_type='video'
        AND NOT EXISTS (SELECT 1 FROM social_post attached
            WHERE attached.creator_account_id=c.creator_account_id AND attached.attachment_content_id=c.content_id)))
      AND c.visibility='public' AND c.publication_state='published'
    AND c.moderation_state='approved' AND c.availability_state='available'
    AND c.safety_state IN ('clean','unscanned') AND c.deleted_at IS NULL
    AND a.account_status='active'
    AND ((c.source_type='catalogue_asset' AND c.rights_state='cleared'
          AND c.media_type IN ('image','video','audio'))
      OR (c.source_type='social_post' AND sp.visibility='public'
          AND sp.publication_state='published' AND sp.creator_account_id=c.creator_account_id
          AND c.rights_state IN ('pending','cleared')
          AND (sp.post_type='text' OR (c.rights_state='cleared' AND EXISTS (
              SELECT 1 FROM content_item asset WHERE asset.content_id=sp.attachment_content_id
                AND asset.creator_account_id=c.creator_account_id AND asset.media_type=sp.post_type
                AND asset.source_type='catalogue_asset' AND asset.visibility='public'
                AND asset.publication_state='published' AND asset.moderation_state='approved'
                AND asset.rights_state='cleared' AND asset.availability_state='available'
                AND asset.safety_state IN ('clean','unscanned') AND asset.deleted_at IS NULL)))))
      AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
       (b.blocker_account_id=p_recipient AND b.blocked_account_id=p_actor)
       OR (b.blocker_account_id=p_actor AND b.blocked_account_id=p_recipient))
 );
$$;


CREATE OR REPLACE FUNCTION mobster_queue_publication_notice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT (NEW.source_type='social_post' OR (NEW.source_type='catalogue_asset' AND NEW.media_type='video' AND NEW.rights_state='cleared')) OR NOT (NEW.publication_state='published' AND NEW.visibility='public'
        AND NEW.moderation_state='approved' AND NEW.rights_state IN ('pending','cleared')
        AND NEW.safety_state IN ('clean','unscanned') AND NEW.availability_state='available'
        AND NEW.deleted_at IS NULL) THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF (OLD.source_type='social_post' OR (OLD.source_type='catalogue_asset' AND OLD.media_type='video' AND OLD.rights_state='cleared')) AND OLD.publication_state='published' AND OLD.visibility='public'
        AND OLD.moderation_state='approved' AND OLD.rights_state IN ('pending','cleared')
        AND OLD.safety_state IN ('clean','unscanned') AND OLD.availability_state='available'
        AND OLD.deleted_at IS NULL THEN RETURN NULL; END IF;
    END IF;
    INSERT INTO mobster_publication_notice_job(content_id) VALUES (NEW.content_id) ON CONFLICT DO NOTHING;
    PERFORM pg_notify('mobster_realtime_pending','ready');
    RETURN NULL;
END;
$$;

CREATE TABLE mobster_live_notice_job (
    room_id uuid PRIMARY KEY REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    admitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    after_account uuid,
    completed_at timestamptz
);
CREATE INDEX mobster_live_notice_pending ON mobster_live_notice_job(admitted_at,room_id)
    WHERE completed_at IS NULL;

CREATE FUNCTION mobster_live_notice_visible(p_room uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
    SELECT 1 FROM native_live_room r
    JOIN content_item c ON c.content_id=r.content_id AND c.creator_account_id=p_actor
    JOIN fluxhub_account a ON a.account_id=p_actor AND a.account_status='active'
    JOIN fluxhub_account viewer ON viewer.account_id=p_recipient AND viewer.account_status='active'
    JOIN account_follow f ON f.followed_account_id=p_actor AND f.follower_account_id=p_recipient
    WHERE r.room_id=p_room AND r.room_state='broadcasting' AND r.started_at<=now()
      AND r.heartbeat_at BETWEEN now()-interval '90 seconds' AND now()
      AND r.scheduled_end>now()
      AND c.source_type='catalogue_asset' AND c.media_type='video'
      AND c.visibility='public' AND c.publication_state='published' AND c.rights_state='cleared'
      AND c.moderation_state='approved' AND c.safety_state='clean'
      AND c.availability_state='available' AND c.deleted_at IS NULL
      AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
        (b.blocker_account_id=p_recipient AND b.blocked_account_id=p_actor)
        OR (b.blocker_account_id=p_actor AND b.blocked_account_id=p_recipient))
 );
$$;

CREATE FUNCTION mobster_queue_live_notice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.room_state<>'broadcasting' OR NEW.last_ingest_action IS DISTINCT FROM 'start'
       OR NEW.last_ingest_sequence<=0 THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF OLD.room_state='broadcasting' THEN RETURN NULL; END IF;
    END IF;
    INSERT INTO mobster_live_notice_job(room_id) VALUES (NEW.room_id) ON CONFLICT DO NOTHING;
    PERFORM pg_notify('mobster_realtime_pending','ready');
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_queue_live_notice AFTER INSERT OR UPDATE OF room_state ON native_live_room
FOR EACH ROW EXECUTE FUNCTION mobster_queue_live_notice();
