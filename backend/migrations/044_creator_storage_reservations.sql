-- Hold creator-owned storage capacity before contacting the provider.
-- Never release an ambiguous/orphan reservation based on time alone.
CREATE TABLE mobster_creator_storage_reservation (
    upload_id UUID PRIMARY KEY,
    owner_account_id UUID NOT NULL,
    connection_id UUID NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('backblaze_b2','cloudflare_r2')),
    provider_subject TEXT NOT NULL CHECK (length(provider_subject) BETWEEN 1 AND 512),
    size_bytes BIGINT NOT NULL CHECK (size_bytes BETWEEN 1 AND 5497558138880),
    reserved_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    released_at TIMESTAMPTZ,
    FOREIGN KEY (connection_id,owner_account_id)
        REFERENCES mobster_creator_cloud_connection(connection_id,owner_account_id) ON DELETE RESTRICT,
    CHECK (released_at IS NULL OR released_at >= reserved_at)
);
CREATE INDEX creator_storage_reservation_active_idx
    ON mobster_creator_storage_reservation(provider,provider_subject)
    WHERE released_at IS NULL;
