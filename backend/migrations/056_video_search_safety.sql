-- Non-destructive moderation projection. Crawl admission does not certify safety.
CREATE TABLE mobster_video_search_safety_review (
    canonical_key TEXT PRIMARY KEY REFERENCES mobster_video_search_document(canonical_key) ON DELETE CASCADE,
    reviewed_observed_at TIMESTAMPTZ NOT NULL,
    reviewed_watch_url TEXT NOT NULL,
    reviewed_title TEXT NOT NULL,
    reviewed_thumbnail_url TEXT NOT NULL,
    classification TEXT NOT NULL CHECK (classification IN ('general','restricted','blocked','unknown')),
    review_source TEXT NOT NULL CHECK (length(review_source) BETWEEN 1 AND 100),
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    CHECK (expires_at > reviewed_at AND expires_at <= reviewed_at + interval '30 days')
);
CREATE INDEX mobster_video_safety_class_idx ON mobster_video_search_safety_review(classification,expires_at);

-- A review of an older observation cannot authorize changed content.
-- Keep the original index intact; expose only current positive decisions.
CREATE VIEW mobster_general_video_search_document AS
SELECT d.*
FROM mobster_video_search_document d
JOIN mobster_video_search_safety_review r ON r.canonical_key=d.canonical_key
WHERE r.classification='general'
  AND r.reviewed_observed_at=d.observed_at
  AND r.reviewed_watch_url=d.watch_url
  AND r.reviewed_title=d.title
  AND r.reviewed_thumbnail_url=d.thumbnail_url
  AND r.expires_at>now();
