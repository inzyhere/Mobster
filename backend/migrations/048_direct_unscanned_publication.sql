-- Record the absence of scanning accurately; do not change existing verdicts.
ALTER TABLE content_item DROP CONSTRAINT content_item_safety_state_check;
ALTER TABLE content_item ADD CONSTRAINT content_item_safety_state_check
    CHECK (safety_state IN ('pending','clean','quarantined','failed','stale','unscanned'));
ALTER TABLE content_item ADD CONSTRAINT content_item_unscanned_media_check
    CHECK (safety_state <> 'unscanned' OR
        (source_type IN ('catalogue_asset','social_post') AND media_type IN ('image','video','audio')));
