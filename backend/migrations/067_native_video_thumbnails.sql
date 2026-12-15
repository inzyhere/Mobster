-- A derived thumbnail is separate from the original video and its publication.
CREATE TABLE mobster_video_thumbnail (
    content_id uuid PRIMARY KEY REFERENCES content_item(content_id) ON DELETE CASCADE,
    source_sha256 char(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','ready','failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    thumbnail_sha256 char(64),
    object_version text,
    CHECK (state <> 'ready' OR (thumbnail_sha256 IS NOT NULL AND object_version IS NOT NULL))
);
CREATE INDEX mobster_video_thumbnail_retry ON mobster_video_thumbnail(next_attempt_at)
    WHERE state='pending';
