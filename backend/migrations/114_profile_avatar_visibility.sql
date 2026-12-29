-- A selected dedicated profile photograph is part of the public profile,
-- not part of private posts or the media catalogue. Exempt only the small
-- verified JPEG created by the dedicated profile-avatar flow. Existing
-- selected ordinary uploads remain private, not silently reclassified.
CREATE POLICY mobster_selected_profile_avatar ON content_item FOR SELECT USING (
  source_type='catalogue_asset' AND post_job IS NULL
  AND visibility='private' AND publication_state='published'
  AND media_type='image' AND mime_type='image/jpeg'
  AND rights_state='cleared' AND moderation_state='approved'
  AND safety_state IN ('clean','unscanned') AND availability_state='available'
  AND deleted_at IS NULL
  AND EXISTS (SELECT FROM mobster_profile_avatar av
      WHERE av.asset_id=content_item.content_id AND av.account_id=content_item.creator_account_id)
  AND EXISTS (SELECT FROM fluxhub_upload_session u
      WHERE u.content_id=content_item.content_id
        AND u.creator_account_id=content_item.creator_account_id
        AND u.visibility='private' AND u.state='verified'
        AND u.actual_size_bytes BETWEEN 1 AND 46080)
  AND EXISTS (SELECT FROM content_asset_rights_declaration d
      WHERE d.content_id=content_item.content_id
        AND d.creator_account_id=content_item.creator_account_id
        AND d.review_state='self_attested' AND d.attested=TRUE
        AND d.rights_basis='authorized'
        AND d.statement_version='2026-12-27-profile-avatar-self-attested')
  AND EXISTS (SELECT FROM fluxhub_account a
      WHERE a.account_id=creator_account_id AND a.account_status='active')
  AND NOT EXISTS (SELECT FROM account_block b WHERE
      (b.blocker_account_id,b.blocked_account_id) IN (
      (nullif(current_setting('mobster.viewer',true),'')::uuid,creator_account_id),
      (creator_account_id,nullif(current_setting('mobster.viewer',true),'')::uuid)))
);
