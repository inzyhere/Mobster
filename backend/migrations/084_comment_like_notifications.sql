-- Native comment likes are one durable notification per actor/comment.
-- No backfill, self-notification or external provider activity in this migration.
ALTER TABLE mobster_notification_preference ADD COLUMN comment_likes boolean NOT NULL DEFAULT true;
ALTER TABLE mobster_notification ADD COLUMN comment_id uuid REFERENCES mobster_post_comment(comment_id) ON DELETE CASCADE;
ALTER TABLE mobster_notification DROP CONSTRAINT mobster_notification_kind_check,
    ADD CONSTRAINT mobster_notification_kind_check CHECK (
        (kind='new_follower' AND post_id IS NULL AND comment_id IS NULL)
        OR (kind IN ('post_like','post_comment','comment_reply') AND post_id IS NOT NULL AND comment_id IS NULL)
        OR (kind='comment_like' AND post_id IS NULL AND comment_id IS NOT NULL));
DROP INDEX mobster_notification_follower_unique;
CREATE UNIQUE INDEX mobster_notification_follower_unique
    ON mobster_notification(recipient_id,actor_id,kind) WHERE post_id IS NULL AND comment_id IS NULL;
CREATE UNIQUE INDEX mobster_notification_comment_unique
    ON mobster_notification(recipient_id,actor_id,kind,comment_id) WHERE comment_id IS NOT NULL;

-- Shared by creation, inbox, badge and dispatch. Recheck current eligibility,
-- both comment participants' relationship to the creator and parent author,
-- and the actual active reaction. External discussion targets fail closed.
CREATE FUNCTION mobster_comment_like_visible(p_comment uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT p_recipient<>p_actor AND EXISTS (
        SELECT 1 FROM mobster_post_comment c
        JOIN mobster_comment_like l ON l.comment_id=c.comment_id AND l.account_id=p_actor
        JOIN content_item ci ON ci.content_id=c.post_id
        JOIN fluxhub_account owner ON owner.account_id=c.author_id AND owner.account_status='active'
        JOIN fluxhub_account actor ON actor.account_id=p_actor AND actor.account_status='active'
        JOIN fluxhub_account creator ON creator.account_id=ci.creator_account_id AND creator.account_status='active'
        LEFT JOIN social_post sp ON sp.post_id=ci.content_id
        WHERE c.comment_id=p_comment AND c.author_id=p_recipient AND c.state='approved'
          AND ci.visibility='public' AND ci.publication_state='published' AND ci.moderation_state='approved'
          AND ci.rights_state IN ('pending','cleared') AND ci.safety_state IN ('clean','unscanned')
          AND ci.availability_state='available' AND ci.deleted_at IS NULL
          AND ((ci.source_type='catalogue_asset' AND ci.media_type IN ('image','audio','video') AND ci.rights_state='cleared')
            OR (ci.source_type='social_post' AND sp.visibility='public' AND sp.publication_state='published'
                AND sp.creator_account_id=ci.creator_account_id AND
                (sp.post_type='text' OR (ci.rights_state='cleared' AND EXISTS (
                    SELECT 1 FROM content_item asset WHERE asset.content_id=sp.attachment_content_id
                    AND asset.creator_account_id=sp.creator_account_id AND asset.media_type=sp.post_type
                    AND asset.source_type='catalogue_asset' AND asset.visibility='public'
                    AND asset.publication_state='published' AND asset.moderation_state='approved'
                    AND asset.rights_state='cleared' AND asset.safety_state IN ('clean','unscanned')
                    AND asset.availability_state='available' AND asset.deleted_at IS NULL)))))
          AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
              (b.blocker_account_id=p_actor AND b.blocked_account_id IN (p_recipient,ci.creator_account_id))
              OR (b.blocked_account_id=p_actor AND b.blocker_account_id IN (p_recipient,ci.creator_account_id))
              OR (b.blocker_account_id=p_recipient AND b.blocked_account_id=ci.creator_account_id)
              OR (b.blocked_account_id=p_recipient AND b.blocker_account_id=ci.creator_account_id))
          AND (c.parent_id IS NULL OR EXISTS (
              SELECT 1 FROM mobster_post_comment parent
              JOIN fluxhub_account pa ON pa.account_id=parent.author_id AND pa.account_status='active'
              WHERE parent.comment_id=c.parent_id AND parent.post_id=c.post_id
                AND parent.parent_id IS NULL AND parent.state='approved'
                AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
                  (b.blocker_account_id=parent.author_id AND b.blocked_account_id IN (p_actor,p_recipient,ci.creator_account_id))
                  OR (b.blocked_account_id=parent.author_id AND b.blocker_account_id IN (p_actor,p_recipient,ci.creator_account_id)))))
    );
$$;

CREATE FUNCTION mobster_comment_like_notice() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_comment uuid; v_actor uuid; v_owner uuid;
BEGIN
    IF TG_OP='INSERT' THEN v_comment:=NEW.comment_id; v_actor:=NEW.account_id;
    ELSE v_comment:=OLD.comment_id; v_actor:=OLD.account_id; END IF;
    SELECT author_id INTO v_owner FROM mobster_post_comment WHERE comment_id=v_comment;
    IF v_owner IS NULL OR v_owner=v_actor THEN RETURN NULL; END IF;
    IF TG_OP='INSERT' AND mobster_comment_like_visible(v_comment,v_owner,v_actor) THEN
        INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,comment_id)
        VALUES(gen_random_uuid(),v_owner,v_actor,'comment_like',v_comment) ON CONFLICT DO NOTHING;
    END IF;
    -- Unlike/re-like refresh existing inbox rows without new push spam.
    PERFORM mobster_realtime_enqueue(v_owner,'notifications');
    PERFORM mobster_realtime_enqueue(v_owner,'comments');
    RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_comment_like_notice AFTER INSERT OR DELETE ON mobster_comment_like
FOR EACH ROW EXECUTE FUNCTION mobster_comment_like_notice();

CREATE OR REPLACE FUNCTION mobster_notification_preference_changed() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM mobster_realtime_emit(NEW.account_id,'notifications');
    ELSIF ROW(NEW.likes,NEW.comments,NEW.replies,NEW.followers,NEW.push_enabled,NEW.comment_likes)
       IS DISTINCT FROM ROW(OLD.likes,OLD.comments,OLD.replies,OLD.followers,OLD.push_enabled,OLD.comment_likes) THEN
        PERFORM mobster_realtime_emit(NEW.account_id,'notifications');
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION mobster_push_queue_notice() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.dismissed_at IS NOT NULL OR NEW.read_at IS NOT NULL THEN RETURN NULL; END IF;
    INSERT INTO mobster_push_outbox(notification_id,binding_id)
    SELECT NEW.notification_id,d.binding_id
    FROM mobster_push_device d
    JOIN fluxhub_auth_session s ON s.session_id=d.session_id
    JOIN mobster_notification_preference p ON p.account_id=s.account_id
    JOIN fluxhub_account owner ON owner.account_id=s.account_id AND owner.account_status='active'
    WHERE s.account_id=NEW.recipient_id AND s.revoked_at IS NULL AND p.push_enabled
      AND CASE NEW.kind WHEN 'post_like' THEN p.likes WHEN 'post_comment' THEN p.comments WHEN 'comment_like' THEN p.comment_likes
           WHEN 'comment_reply' THEN p.replies WHEN 'new_follower' THEN p.followers ELSE false END
      AND EXISTS (SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
          AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())
    ON CONFLICT DO NOTHING;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION mobster_push_cancel_preference() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT NEW.push_enabled OR NOT NEW.likes OR NOT NEW.comments OR NOT NEW.replies OR NOT NEW.followers OR NOT NEW.comment_likes THEN
        UPDATE mobster_push_outbox q SET outcome='suppressed',finished_at=clock_timestamp(),
            lease_id=NULL,lease_until=NULL
        FROM mobster_notification n
        WHERE q.notification_id=n.notification_id AND n.recipient_id=NEW.account_id AND q.outcome IS NULL
          AND (NOT NEW.push_enabled OR NOT CASE n.kind WHEN 'post_like' THEN NEW.likes
               WHEN 'post_comment' THEN NEW.comments WHEN 'comment_like' THEN NEW.comment_likes WHEN 'comment_reply' THEN NEW.replies
               WHEN 'new_follower' THEN NEW.followers ELSE false END);
    END IF;
    RETURN NULL;
END;
$$;
