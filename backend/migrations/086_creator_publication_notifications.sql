-- Public native social publications only; uploaded media attachments must not
-- independently notify followers. Durable first-publication marker prevents
-- a withdrawal/republish cycle from notifying again or backfilling followers.
ALTER TABLE mobster_notification DROP CONSTRAINT mobster_notification_kind_check,
 ADD CONSTRAINT mobster_notification_kind_check CHECK (
    (kind='new_follower' AND post_id IS NULL AND comment_id IS NULL)
    OR (kind IN ('post_like','post_comment','comment_reply','creator_publication') AND post_id IS NOT NULL AND comment_id IS NULL)
    OR (kind='comment_like' AND post_id IS NULL AND comment_id IS NOT NULL));
CREATE TABLE mobster_publication_notice_job (
    content_id uuid PRIMARY KEY REFERENCES content_item(content_id) ON DELETE CASCADE,
    admitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    after_account uuid,
    completed_at timestamptz
);
CREATE INDEX mobster_publication_notice_pending ON mobster_publication_notice_job(admitted_at,content_id)
    WHERE completed_at IS NULL;

CREATE FUNCTION mobster_publication_notice_visible(p_post uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
    SELECT 1 FROM content_item c
    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
    JOIN social_post sp ON sp.post_id=c.content_id
    JOIN account_follow f ON f.followed_account_id=c.creator_account_id AND f.follower_account_id=p_recipient
    JOIN fluxhub_account viewer ON viewer.account_id=p_recipient AND viewer.account_status='active'
    WHERE c.content_id=p_post AND c.creator_account_id=p_actor AND c.source_type='social_post'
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

CREATE FUNCTION mobster_queue_publication_notice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.source_type<>'social_post' OR NOT (NEW.publication_state='published' AND NEW.visibility='public'
        AND NEW.moderation_state='approved' AND NEW.rights_state IN ('pending','cleared')
        AND NEW.safety_state IN ('clean','unscanned') AND NEW.availability_state='available'
        AND NEW.deleted_at IS NULL) THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF OLD.publication_state='published' AND OLD.visibility='public'
        AND OLD.moderation_state='approved' AND OLD.rights_state IN ('pending','cleared')
        AND OLD.safety_state IN ('clean','unscanned') AND OLD.availability_state='available'
        AND OLD.deleted_at IS NULL THEN RETURN NULL; END IF;
    END IF;
    INSERT INTO mobster_publication_notice_job(content_id) VALUES (NEW.content_id) ON CONFLICT DO NOTHING;
    PERFORM pg_notify('mobster_realtime_pending','ready');
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_queue_publication_notice AFTER INSERT OR UPDATE OF
    publication_state,visibility,moderation_state,rights_state,safety_state,availability_state,deleted_at
ON content_item FOR EACH ROW EXECUTE FUNCTION mobster_queue_publication_notice();
