-- Durable reservation survives hard deletion of the original.
CREATE TABLE mobster_video_rendition (
    content_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    source_sha256 char(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    source_version text NOT NULL,
    quality integer NOT NULL CHECK (quality IN (144,240,360,480,720,1080)),
    state text NOT NULL CHECK (state IN ('pending','ready','unsupported','failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    reserved_bytes bigint NOT NULL CHECK (reserved_bytes BETWEEN 0 AND 67108864),
    width integer, height integer, size_bytes bigint,
    rendition_sha256 char(64), object_version text,
    stale_since timestamptz,
    PRIMARY KEY(content_id,source_sha256,source_version,quality),
    CHECK (state<>'ready' OR (
        width IS NOT NULL AND height IS NOT NULL AND LEAST(width,height)=quality
        AND size_bytes IS NOT NULL AND size_bytes BETWEEN 1 AND reserved_bytes
        AND rendition_sha256 IS NOT NULL AND rendition_sha256 ~ '^[0-9a-f]{64}$'
        AND object_version IS NOT NULL))
);
CREATE INDEX mobster_rendition_owner ON mobster_video_rendition(owner_id) WHERE reserved_bytes>0;
CREATE INDEX mobster_rendition_retry ON mobster_video_rendition(next_attempt_at) WHERE state='pending';
