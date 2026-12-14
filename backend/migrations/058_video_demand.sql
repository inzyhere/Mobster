-- No search text, account identifiers or provider responses in coordination state.
CREATE TABLE mobster_video_demand (
    fingerprint bytea PRIMARY KEY CHECK (octet_length(fingerprint)=32),
    generation uuid NOT NULL,
    state text NOT NULL CHECK (state IN ('discovering','complete','partial','unavailable','limited')),
    expires_at timestamptz NOT NULL
);
CREATE INDEX mobster_video_demand_expiry ON mobster_video_demand(expires_at);

-- Permission to harvest sitemaps does not imply permission to crawl HTML
-- or rely on an editorial rating. Both grants require a separate review.
ALTER TABLE mobster_video_crawl_source
    ADD COLUMN watch_allowed boolean NOT NULL DEFAULT false,
    ADD COLUMN editorial_ratings boolean NOT NULL DEFAULT false,
    ADD COLUMN watch_after timestamptz NOT NULL DEFAULT now();

CREATE TABLE mobster_video_watch_job (
    watch_url text PRIMARY KEY CHECK (length(watch_url) BETWEEN 10 AND 2048),
    origin text NOT NULL REFERENCES mobster_video_crawl_source(origin) ON DELETE CASCADE,
    due timestamptz NOT NULL DEFAULT now(),
    priority smallint NOT NULL DEFAULT 0 CHECK (priority BETWEEN 0 AND 2),
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 10),
    lease_id uuid,
    lease_until timestamptz,
    outcome text CHECK (outcome IN ('general','review','withdrawn','retry')),
    CHECK ((lease_id IS NULL)=(lease_until IS NULL))
);
CREATE INDEX mobster_video_watch_due ON mobster_video_watch_job(due,origin);
CREATE INDEX mobster_video_watch_origin ON mobster_video_watch_job(origin);

CREATE TABLE mobster_video_provider_budget (
    provider text PRIMARY KEY,
    next_at timestamptz NOT NULL,
    failures smallint NOT NULL DEFAULT 0 CHECK (failures BETWEEN 0 AND 10)
);

-- Keep automated verdicts distinct from operator decisions. Disabling
-- editorial trust revokes all related automated admissions immediately.
ALTER TABLE mobster_video_search_safety_review
    ADD COLUMN rating_origin text REFERENCES mobster_video_crawl_source(origin) ON DELETE CASCADE,
    ADD COLUMN rating text,
    ADD CONSTRAINT video_rating_evidence CHECK (
        (rating_origin IS NULL AND rating IS NULL) OR
        (rating_origin IS NOT NULL AND rating IS NOT NULL AND rating IN ('TV-G','TV-Y','G'))
    );
CREATE OR REPLACE VIEW mobster_general_video_search_document AS
SELECT d.*
FROM mobster_video_search_document d
JOIN mobster_video_search_safety_review r USING (canonical_key)
LEFT JOIN mobster_video_crawl_source s ON s.origin=r.rating_origin
WHERE r.classification='general'
  AND r.reviewed_observed_at=d.observed_at
  AND r.reviewed_watch_url=d.watch_url
  AND r.reviewed_title=d.title
  AND r.reviewed_thumbnail_url=d.thumbnail_url
  AND r.expires_at>now()
  AND (r.rating_origin IS NULL OR
       (s.enabled AND s.watch_allowed AND s.editorial_ratings AND s.origin='https://'||d.domain));

-- A short-lived link between a demand generation and its validation work.
CREATE TABLE mobster_video_validation (
    fingerprint bytea REFERENCES mobster_video_demand(fingerprint) ON DELETE CASCADE,
    watch_url text REFERENCES mobster_video_watch_job(watch_url) ON DELETE CASCADE,
    deadline timestamptz NOT NULL DEFAULT now()+interval '20 seconds',
    PRIMARY KEY (fingerprint,watch_url)
);
CREATE INDEX mobster_video_validation_watch ON mobster_video_validation(watch_url);
