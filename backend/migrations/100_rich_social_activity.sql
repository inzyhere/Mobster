-- Store precise comment destinations and emit once at approval, never when a draft
-- is submitted. Legacy post-scoped notices remain readable; no guessed backfill.
ALTER TABLE mobster_post_comment ADD COLUMN reply_to_id uuid
    REFERENCES mobster_post_comment(comment_id) ON DELETE SET NULL;
ALTER TABLE mobster_notification DROP CONSTRAINT mobster_notification_kind_check,
 ADD CONSTRAINT mobster_notification_kind_check CHECK (
    (kind='new_follower' AND post_id IS NULL AND comment_id IS NULL AND room_id IS NULL)
    OR (kind IN ('post_like','post_comment','comment_reply','creator_publication','post_mention','post_share','shared_with_you')
        AND post_id IS NOT NULL AND comment_id IS NULL AND room_id IS NULL)
    OR (kind IN ('comment_like','post_comment','comment_reply','comment_mention')
        AND post_id IS NULL AND comment_id IS NOT NULL AND room_id IS NULL)
    OR (kind='creator_live' AND post_id IS NULL AND comment_id IS NULL AND room_id IS NOT NULL));

CREATE FUNCTION mobster_activity_content_visible(p_post uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
    SELECT 1 FROM content_item ci
    JOIN fluxhub_account recipient ON recipient.account_id=p_recipient AND recipient.account_status='active'
    JOIN fluxhub_account actor ON actor.account_id=p_actor AND actor.account_status='active'
    JOIN fluxhub_account creator ON creator.account_id=ci.creator_account_id AND creator.account_status='active'
    LEFT JOIN social_post sp ON sp.post_id=ci.content_id
    WHERE ci.content_id=p_post AND ci.visibility='public' AND ci.publication_state='published'
      AND ci.moderation_state='approved' AND ci.rights_state IN ('pending','cleared')
      AND ci.safety_state IN ('clean','unscanned') AND ci.availability_state='available' AND ci.deleted_at IS NULL
      AND ((ci.source_type='catalogue_asset' AND ci.media_type IN ('image','audio','video') AND ci.rights_state='cleared')
        OR (ci.source_type='social_post' AND sp.visibility='public' AND sp.publication_state='published'
            AND sp.creator_account_id=ci.creator_account_id
            AND (sp.post_type='text' OR (ci.rights_state='cleared' AND EXISTS (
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
 );
$$;

CREATE FUNCTION mobster_activity_comment_visible(p_comment uuid,p_recipient uuid,p_actor uuid,p_kind text)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS (
    SELECT 1 FROM mobster_post_comment c JOIN content_item ci ON ci.content_id=c.post_id
    WHERE c.comment_id=p_comment AND c.state='approved' AND c.author_id=p_actor
      AND mobster_activity_content_visible(c.post_id,p_recipient,p_actor)
      AND (c.parent_id IS NULL OR EXISTS (
          SELECT 1 FROM mobster_post_comment parent
          JOIN fluxhub_account pa ON pa.account_id=parent.author_id AND pa.account_status='active'
          WHERE parent.comment_id=c.parent_id AND parent.post_id=c.post_id
            AND parent.parent_id IS NULL AND parent.state='approved'
            AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
              (b.blocker_account_id=parent.author_id AND b.blocked_account_id IN (p_actor,p_recipient,ci.creator_account_id))
              OR (b.blocked_account_id=parent.author_id AND b.blocker_account_id IN (p_actor,p_recipient,ci.creator_account_id)))))
      AND CASE p_kind
          WHEN 'post_comment' THEN ci.creator_account_id=p_recipient
          WHEN 'comment_reply' THEN EXISTS (
            SELECT 1 FROM mobster_post_comment target
            WHERE target.comment_id=COALESCE(c.reply_to_id,c.parent_id) AND target.post_id=c.post_id
              AND target.state='approved' AND target.author_id=p_recipient
              AND (target.comment_id=c.parent_id OR target.parent_id=c.parent_id))
          WHEN 'comment_mention' THEN true -- resolved immutable recipient ID at approval
          ELSE false END
 );
$$;

-- Only real standalone @handles, not email addresses or substrings. Bound
-- fan-out per event. The reserved legacy username namespace is never exposed.
CREATE FUNCTION mobster_activity_mentions(p_body text) RETURNS SETOF uuid
LANGUAGE sql STABLE AS $$
 SELECT DISTINCT a.account_id FROM regexp_matches(lower(coalesce(p_body,'')),
   '(?<![a-z0-9_@.])@([a-z0-9_]{3,32})(?![a-z0-9_])','g') AS m(handle)
 JOIN fluxhub_account a ON a.username=(m.handle)[1]
 WHERE a.account_status='active' AND left(a.username,2)<>'m_'
 ORDER BY a.account_id LIMIT 20;
$$;

-- Replace the old post-scoped reply producer. One primary event per recipient:
-- explicit reply wins over comment-on-post, which wins over textual mention.
DROP TRIGGER mobster_realtime_reply_notice ON mobster_post_comment;
CREATE FUNCTION mobster_activity_approved_comment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.state<>'approved' THEN RETURN NULL; END IF;
 IF TG_OP='UPDATE' THEN IF OLD.state='approved' THEN RETURN NULL; END IF; END IF;
 INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,comment_id)
 SELECT gen_random_uuid(),dest.recipient,NEW.author_id,dest.kind,NEW.comment_id FROM (
   SELECT DISTINCT ON (recipient) recipient,kind FROM (
     SELECT c.author_id AS recipient,'comment_reply' AS kind,1 AS priority FROM mobster_post_comment c
       WHERE c.comment_id=COALESCE(NEW.reply_to_id,NEW.parent_id) AND c.post_id=NEW.post_id
     UNION ALL SELECT ci.creator_account_id,'post_comment',2 FROM content_item ci WHERE ci.content_id=NEW.post_id
     UNION ALL SELECT m,'comment_mention',3 FROM mobster_activity_mentions(NEW.body) AS m
   ) candidates WHERE recipient<>NEW.author_id ORDER BY recipient,priority
 ) dest WHERE mobster_activity_comment_visible(NEW.comment_id,dest.recipient,NEW.author_id,dest.kind)
 ON CONFLICT DO NOTHING;
 RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_activity_approved_comment AFTER INSERT OR UPDATE OF state ON mobster_post_comment
FOR EACH ROW EXECUTE FUNCTION mobster_activity_approved_comment();

-- Caption/text post mentions are emitted after public approval. If a follower
-- also receives a publication notice, that separate event is still legitimate.
CREATE FUNCTION mobster_activity_post_mentions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.source_type<>'social_post' OR NEW.publication_state<>'published'
    OR NEW.visibility<>'public' OR NEW.moderation_state<>'approved' THEN RETURN NULL; END IF;
 IF TG_OP='UPDATE' THEN
    IF OLD.publication_state='published' AND OLD.visibility='public' AND OLD.moderation_state='approved'
       AND OLD.body_text IS NOT DISTINCT FROM NEW.body_text
       AND OLD.availability_state IS NOT DISTINCT FROM NEW.availability_state
       AND OLD.rights_state IS NOT DISTINCT FROM NEW.rights_state
       AND OLD.safety_state IS NOT DISTINCT FROM NEW.safety_state THEN RETURN NULL; END IF;
 END IF;
 INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,post_id)
 SELECT gen_random_uuid(),m,NEW.creator_account_id,'post_mention',NEW.content_id
 FROM mobster_activity_mentions(NEW.body_text) AS m
 WHERE mobster_activity_content_visible(NEW.content_id,m,NEW.creator_account_id)
 ON CONFLICT DO NOTHING;
 RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_activity_post_mentions AFTER INSERT OR UPDATE OF publication_state,visibility,moderation_state,body_text,availability_state,rights_state,safety_state
ON content_item FOR EACH ROW EXECUTE FUNCTION mobster_activity_post_mentions();

-- Native social post creation inserts content_item before social_post in the
-- same transaction. Run after the second half exists as well.
CREATE FUNCTION mobster_activity_social_post_insert() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,post_id)
 SELECT gen_random_uuid(),m,NEW.creator_account_id,'post_mention',NEW.post_id
 FROM mobster_activity_mentions(NEW.body_text) AS m
 WHERE mobster_activity_content_visible(NEW.post_id,m,NEW.creator_account_id)
 ON CONFLICT DO NOTHING;
 RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_activity_social_post_insert AFTER INSERT ON social_post
FOR EACH ROW EXECUTE FUNCTION mobster_activity_social_post_insert();

CREATE FUNCTION mobster_activity_comment_removed() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid;
BEGIN
 IF OLD.state<>'approved' OR NEW.state='approved' THEN RETURN NULL; END IF;
 FOR target IN SELECT DISTINCT recipient_id FROM mobster_notification
   WHERE comment_id=OLD.comment_id
 LOOP
   PERFORM mobster_realtime_enqueue(target,'notifications');
 END LOOP;
 RETURN NULL;
END;
$$;
CREATE TRIGGER mobster_activity_comment_removed AFTER UPDATE OF state ON mobster_post_comment
FOR EACH ROW EXECUTE FUNCTION mobster_activity_comment_removed();

-- A confirmed Mobster-to-Mobster share is not the Android share chooser.
-- The recipient must follow the sender; no unsolicited private delivery.
CREATE FUNCTION mobster_share_public_post(p_actor uuid,p_post uuid,p_username text)
RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE recipient uuid; creator uuid; inserted_count integer;
BEGIN
 SELECT a.account_id INTO recipient FROM fluxhub_account a JOIN account_follow f
   ON f.follower_account_id=a.account_id AND f.followed_account_id=p_actor
   WHERE a.username=lower(p_username) AND a.account_status='active' AND left(a.username,2)<>'m_';
 SELECT creator_account_id INTO creator FROM content_item WHERE content_id=p_post;
 IF recipient IS NULL OR creator IS NULL OR NOT mobster_activity_content_visible(p_post,recipient,p_actor)
    OR (creator<>p_actor AND NOT mobster_activity_content_visible(p_post,creator,p_actor)) THEN RETURN false; END IF;
 INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,post_id)
 VALUES(gen_random_uuid(),recipient,p_actor,'shared_with_you',p_post) ON CONFLICT DO NOTHING;
 GET DIAGNOSTICS inserted_count=ROW_COUNT;
 IF creator<>p_actor AND creator<>recipient AND inserted_count>0 THEN
   INSERT INTO mobster_notification(notification_id,recipient_id,actor_id,kind,post_id)
   VALUES(gen_random_uuid(),creator,p_actor,'post_share',p_post) ON CONFLICT DO NOTHING;
 END IF;
 RETURN true;
END;
$$;
