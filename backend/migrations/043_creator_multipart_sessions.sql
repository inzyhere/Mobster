-- Creator multipart transfers retain their original connection and destination.
-- Existing Neon uploads remain unchanged. No transfer or subscription is activated.
ALTER TABLE mobster_creator_cloud_connection
    ADD CONSTRAINT creator_cloud_connection_owner_unique
    UNIQUE (connection_id, owner_account_id);
CREATE TABLE mobster_creator_multipart_session (
    upload_id UUID PRIMARY KEY,
    owner_account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    connection_id UUID NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('backblaze_b2','cloudflare_r2')),
    provider_subject TEXT NOT NULL CHECK (length(provider_subject) BETWEEN 1 AND 512),
    provider_bucket_id TEXT NOT NULL CHECK (length(provider_bucket_id) BETWEEN 1 AND 512),
    bucket_name TEXT NOT NULL CHECK (bucket_name ~ '^[A-Za-z0-9-]{3,63}$'),
    provider_upload_id TEXT NOT NULL CHECK (length(provider_upload_id) BETWEEN 1 AND 2048),
    size_bytes BIGINT NOT NULL CHECK (size_bytes BETWEEN 1 AND 5497558138880),
    part_size BIGINT NOT NULL CHECK (part_size BETWEEN 5242880 AND 5368709120),
    state TEXT NOT NULL DEFAULT 'uploading'
        CHECK (state IN ('uploading','completing','completed','aborting','aborted','recovery_required')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (connection_id, owner_account_id)
        REFERENCES mobster_creator_cloud_connection(connection_id, owner_account_id) ON DELETE RESTRICT,
    CHECK (expires_at > created_at),
    CHECK ((size_bytes + part_size - 1) / part_size <= 10000)
);
CREATE INDEX creator_multipart_owner_idx ON mobster_creator_multipart_session(owner_account_id, created_at DESC);
CREATE INDEX creator_multipart_expiry_idx ON mobster_creator_multipart_session(expires_at)
    WHERE state IN ('uploading','completing','aborting','recovery_required');
