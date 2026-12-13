-- Legacy records are retained for diagnostics but excluded from strict search.
ALTER TABLE mobster_video_search_document ADD COLUMN admission_kind TEXT NOT NULL DEFAULT 'legacy'
  CHECK (admission_kind IN ('legacy','primary_watch'));
CREATE INDEX mobster_primary_video_title_idx ON mobster_video_search_document
  USING GIN(title_tokens) WHERE admission_kind='primary_watch';
