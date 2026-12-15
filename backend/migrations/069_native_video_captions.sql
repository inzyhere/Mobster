-- One version-bound automatic original-language track per native video.
CREATE TABLE mobster_video_caption (
    content_id uuid PRIMARY KEY REFERENCES content_item(content_id) ON DELETE CASCADE,
    source_sha256 char(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    source_version text NOT NULL,
    state text NOT NULL CHECK (state IN ('processing','pending','ready','no_speech','failed','unsupported')),
    attempts integer NOT NULL CHECK (attempts BETWEEN 1 AND 3),
    lease_token uuid,
    lease_until timestamptz,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    language text CHECK (language ~ '^[a-z]{2,3}$'),
    webvtt text CHECK (octet_length(webvtt) <= 262144),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((state='processing') = (lease_token IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK ((state='ready' AND language IS NOT NULL AND webvtt IS NOT NULL)
        OR (state<>'ready' AND language IS NULL AND webvtt IS NULL))
);
CREATE INDEX mobster_video_caption_retry ON mobster_video_caption(next_attempt_at)
    WHERE state IN ('pending','processing');
