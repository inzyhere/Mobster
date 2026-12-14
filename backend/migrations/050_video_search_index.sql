-- Durable first-party video metadata projection; never store stream URLs.
CREATE TABLE mobster_video_search_document (
    canonical_key TEXT PRIMARY KEY CHECK (length(canonical_key) BETWEEN 1 AND 2048),
    watch_url TEXT NOT NULL CHECK (length(watch_url) BETWEEN 1 AND 2048 AND watch_url LIKE 'https://%'),
    publisher_sitemap TEXT NOT NULL CHECK (length(publisher_sitemap) BETWEEN 1 AND 2048),
    domain TEXT NOT NULL CHECK (length(domain) BETWEEN 1 AND 253),
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 300),
    thumbnail_url TEXT NOT NULL CHECK (length(thumbnail_url) BETWEEN 1 AND 2048 AND thumbnail_url LIKE 'https://%'),
    duration_seconds INTEGER CHECK (duration_seconds BETWEEN 1 AND 864000),
    published_at TIMESTAMPTZ,
    season_number INTEGER CHECK (season_number BETWEEN 0 AND 999),
    episode_number INTEGER CHECK (episode_number BETWEEN 0 AND 999),
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    title_tokens TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple'::regconfig,title)) STORED,
    CHECK ((season_number IS NULL) = (episode_number IS NULL))
);
CREATE INDEX mobster_video_search_title_idx ON mobster_video_search_document USING GIN(title_tokens);
CREATE INDEX mobster_video_search_freshness_idx ON mobster_video_search_document(observed_at DESC);
