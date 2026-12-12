-- Search only eligible native audio. Full-text title search supports multilingual tokens
-- without requiring an external search service or language-specific stemming.
CREATE INDEX content_public_music_title_fts_idx ON content_item
    USING GIN (to_tsvector('simple', title))
    WHERE media_type = 'audio' AND source_type = 'catalogue_asset'
      AND visibility = 'public' AND publication_state = 'published'
      AND rights_state = 'cleared' AND moderation_state = 'approved'
      AND safety_state = 'clean' AND availability_state = 'available'
      AND deleted_at IS NULL;
