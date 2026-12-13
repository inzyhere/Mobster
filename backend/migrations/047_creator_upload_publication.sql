-- One creator publication outcome per completed multipart upload.
-- References exact verified version; no provider URLs or credentials.
CREATE TABLE mobster_creator_upload_publication (
    upload_id UUID PRIMARY KEY REFERENCES mobster_creator_multipart_session(upload_id) ON DELETE RESTRICT,
    request_sha256 CHAR(64) NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64}$'),
    media_sha256 CHAR(64) NOT NULL CHECK (media_sha256 ~ '^[0-9a-f]{64}$'),
    version_id TEXT NOT NULL CHECK (length(version_id) BETWEEN 1 AND 1024 AND version_id <> 'null'),
    content_id UUID UNIQUE REFERENCES content_item(content_id) ON DELETE RESTRICT,
    storage_location_id UUID UNIQUE REFERENCES fluxhub_content_storage_location(storage_location_id) ON DELETE RESTRICT,
    state TEXT NOT NULL CHECK (state IN ('published','rejected')),
    failure_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK ((state='published' AND content_id IS NOT NULL AND storage_location_id IS NOT NULL AND failure_code IS NULL)
        OR (state='rejected' AND content_id IS NULL AND storage_location_id IS NULL AND failure_code IS NOT NULL))
);
