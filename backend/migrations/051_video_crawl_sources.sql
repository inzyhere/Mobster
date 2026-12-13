-- Operator-approved publisher sources. No public registration or crawl API.
CREATE TABLE mobster_video_crawl_source (
    origin TEXT PRIMARY KEY CHECK (length(origin) BETWEEN 9 AND 300 AND origin LIKE 'https://%'),
    enabled BOOLEAN NOT NULL DEFAULT false,
    pending JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(pending)='array' AND jsonb_array_length(pending)<=2000),
    seen JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(seen)='array' AND jsonb_array_length(seen)<=2000),
    consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_failures BETWEEN 0 AND 10),
    next_due_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_token UUID,
    lease_until TIMESTAMPTZ,
    last_finished_at TIMESTAMPTZ,
    last_error TEXT CHECK (last_error IN ('publisher_unavailable','sitemap_unavailable')),
    last_record_count INTEGER NOT NULL DEFAULT 0 CHECK (last_record_count BETWEEN 0 AND 5000),
    CHECK ((lease_token IS NULL)=(lease_until IS NULL))
);
CREATE INDEX mobster_video_crawl_due_idx ON mobster_video_crawl_source(next_due_at,origin) WHERE enabled;
