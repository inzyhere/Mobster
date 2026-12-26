-- Keep the primary column and GIN-indexed ordered tail used since 060.
ALTER TABLE social_post DROP CONSTRAINT social_gallery_size,
  ADD CONSTRAINT social_gallery_size CHECK (cardinality(extra_image_ids)=0 OR
    (post_type IN ('image','video') AND visibility='public'
      AND attachment_content_id IS NOT NULL AND cardinality(extra_image_ids)<=9));

-- A device upload reserved for one post can never be published separately.
ALTER TABLE content_item ADD COLUMN post_job uuid;
CREATE INDEX pending_post_uploads ON content_item(updated_at)
  WHERE post_job IS NOT NULL AND publication_state='draft';

CREATE FUNCTION mobster_gallery_ready(owner_id uuid, extras uuid[])
RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT COALESCE(cardinality(extras),0)=0 OR cardinality(extras)=(
    SELECT count(*) FROM content_item c WHERE c.content_id=ANY(extras)
      AND c.creator_account_id=owner_id AND c.source_type='catalogue_asset'
      AND c.media_type IN ('image','video') AND c.visibility='public'
      AND c.publication_state='published' AND c.moderation_state='approved'
      AND c.rights_state='cleared' AND c.safety_state IN ('clean','unscanned')
      AND c.availability_state='available' AND c.deleted_at IS NULL)
$$;

-- Only the parent emits a publication job, including for video-first posts.
DROP TRIGGER mobster_queue_publication_notice ON content_item;
CREATE TRIGGER mobster_queue_publication_notice AFTER INSERT OR UPDATE OF
    publication_state,visibility,moderation_state,rights_state,safety_state,availability_state,deleted_at
ON content_item FOR EACH ROW WHEN (NEW.post_job IS NULL)
EXECUTE FUNCTION mobster_queue_publication_notice();

-- Keep all legacy block, recipient and moderation predicates in force.
ALTER FUNCTION mobster_publication_notice_visible(uuid,uuid,uuid) RENAME TO mobster_notice_visible_v87;
CREATE FUNCTION mobster_publication_notice_visible(p_post uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT mobster_notice_visible_v87(p_post,p_recipient,p_actor)
 AND NOT EXISTS (SELECT 1 FROM social_post p WHERE
   (cardinality(p.extra_image_ids)>0 AND p.extra_image_ids @> ARRAY[p_post])
   OR (p.post_id=p_post AND NOT mobster_gallery_ready(p.creator_account_id,p.extra_image_ids)))
$$;
ALTER FUNCTION mobster_activity_content_visible(uuid,uuid,uuid) RENAME TO mobster_content_visible_v100;
CREATE FUNCTION mobster_activity_content_visible(p_post uuid,p_recipient uuid,p_actor uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT mobster_content_visible_v100(p_post,p_recipient,p_actor)
 AND NOT EXISTS (SELECT 1 FROM social_post p WHERE p.post_id=p_post
   AND NOT mobster_gallery_ready(p.creator_account_id,p.extra_image_ids))
$$;
