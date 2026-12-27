-- Extend the same inbox/FCM eligibility to public external discussion participants
-- and standalone public audio/image uploads. No historic backfill or new queue.
CREATE FUNCTION mobster_external_notice_participants(p_comment uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
   SELECT 1 FROM mobster_post_comment c
   JOIN mobster_discussion_target t ON t.target_id=c.post_id AND t.external_key IS NOT NULL
   JOIN fluxhub_account author ON author.account_id=c.author_id AND author.account_status='active'
   JOIN fluxhub_account recipient ON recipient.account_id=p_recipient AND recipient.account_status='active'
   JOIN fluxhub_account actor ON actor.account_id=p_actor AND actor.account_status='active'
   WHERE c.comment_id=p_comment AND c.state='approved'
     AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
       (b.blocker_account_id=p_actor AND b.blocked_account_id IN (p_recipient,c.author_id))
       OR (b.blocked_account_id=p_actor AND b.blocker_account_id IN (p_recipient,c.author_id))
       OR (b.blocker_account_id=p_recipient AND b.blocked_account_id=c.author_id)
       OR (b.blocked_account_id=p_recipient AND b.blocker_account_id=c.author_id))
     AND (c.parent_id IS NULL OR EXISTS (
       SELECT 1 FROM mobster_post_comment parent
       JOIN fluxhub_account pa ON pa.account_id=parent.author_id AND pa.account_status='active'
       WHERE parent.comment_id=c.parent_id AND parent.post_id=c.post_id
         AND parent.parent_id IS NULL AND parent.state='approved'
         AND NOT EXISTS (SELECT 1 FROM account_block b WHERE
           (b.blocker_account_id=parent.author_id AND b.blocked_account_id IN (p_actor,p_recipient))
           OR (b.blocked_account_id=parent.author_id AND b.blocker_account_id IN (p_actor,p_recipient)))))
 );
$$;

CREATE OR REPLACE FUNCTION mobster_activity_comment_visible(p_comment uuid,p_recipient uuid,p_actor uuid,p_kind text)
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
 ) OR (mobster_external_notice_participants(p_comment,p_recipient,p_actor)
 AND EXISTS (
   SELECT 1 FROM mobster_post_comment c WHERE c.comment_id=p_comment AND c.author_id=p_actor
    AND CASE p_kind
       WHEN 'comment_reply' THEN EXISTS (SELECT 1 FROM mobster_post_comment target
           WHERE target.comment_id=COALESCE(c.reply_to_id,c.parent_id) AND target.post_id=c.post_id
             AND target.state='approved' AND target.author_id=p_recipient
             AND (target.comment_id=c.parent_id OR target.parent_id=c.parent_id))
       WHEN 'comment_mention' THEN true
       ELSE false END
 ));
$$;

CREATE OR REPLACE FUNCTION mobster_comment_like_visible(p_comment uuid,p_recipient uuid,p_actor uuid)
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
    ) OR (mobster_external_notice_participants(p_comment,p_recipient,p_actor)
 AND EXISTS (SELECT 1 FROM mobster_post_comment c JOIN mobster_comment_like l ON l.comment_id=c.comment_id
       WHERE c.comment_id=p_comment AND c.author_id=p_recipient AND l.account_id=p_actor));
$$;

CREATE OR REPLACE FUNCTION mobster_notice_visible_v87(p_post uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT p_recipient<>p_actor AND EXISTS (
    SELECT 1 FROM content_item c
    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
    LEFT JOIN social_post sp ON sp.post_id=c.content_id
    JOIN account_follow f ON f.followed_account_id=c.creator_account_id AND f.follower_account_id=p_recipient
    JOIN fluxhub_account viewer ON viewer.account_id=p_recipient AND viewer.account_status='active'
    WHERE c.content_id=p_post AND c.post_job IS NULL AND c.creator_account_id=p_actor AND (c.source_type<>'catalogue_asset' OR (c.media_type IN ('video','audio','image')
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
    IF NOT (NEW.source_type='social_post' OR (NEW.source_type='catalogue_asset' AND NEW.media_type IN ('video','audio','image') AND NEW.rights_state='cleared')) OR NOT (NEW.publication_state='published' AND NEW.visibility='public'
        AND NEW.moderation_state='approved' AND NEW.rights_state IN ('pending','cleared')
        AND NEW.safety_state IN ('clean','unscanned') AND NEW.availability_state='available'
        AND NEW.deleted_at IS NULL) THEN RETURN NULL; END IF;
    IF TG_OP='UPDATE' THEN
        IF (OLD.source_type='social_post' OR (OLD.source_type='catalogue_asset' AND OLD.media_type IN ('video','audio','image') AND OLD.rights_state='cleared')) AND OLD.publication_state='published' AND OLD.visibility='public'
        AND OLD.moderation_state='approved' AND OLD.rights_state IN ('pending','cleared')
        AND OLD.safety_state IN ('clean','unscanned') AND OLD.availability_state='available'
        AND OLD.deleted_at IS NULL THEN RETURN NULL; END IF;
    END IF;
    INSERT INTO mobster_publication_notice_job(content_id) VALUES (NEW.content_id) ON CONFLICT DO NOTHING;
    PERFORM pg_notify('mobster_realtime_pending','ready');
    RETURN NULL;
END;
$$;
