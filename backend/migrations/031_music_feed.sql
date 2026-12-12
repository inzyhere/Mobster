ALTER TABLE feed_event DROP CONSTRAINT feed_event_surface_check;
ALTER TABLE feed_event ADD CONSTRAINT feed_event_surface_check
    CHECK (surface IN ('home','topic','search','creator','shorts','music'));
CREATE INDEX content_public_music_feed_idx ON content_item (published_at DESC, content_id DESC)
    WHERE media_type = 'audio' AND source_type = 'catalogue_asset' AND visibility = 'public'
      AND publication_state = 'published' AND rights_state = 'cleared'
      AND moderation_state = 'approved' AND safety_state = 'clean'
      AND availability_state = 'available' AND deleted_at IS NULL;
CREATE INDEX feed_event_music_account_idx ON feed_event (account_id, occurred_at DESC, event_row_id DESC)
    WHERE surface = 'music';
CREATE INDEX feed_event_music_session_idx ON feed_event (feed_session_id, occurred_at DESC, event_row_id DESC)
    WHERE surface = 'music';
