-- Durable intent is committed before the first external multipart mutation.
-- A provider timeout must not cause a second remote initiation for the same ID.
CREATE TABLE mobster_creator_multipart_intent (
    upload_id UUID PRIMARY KEY REFERENCES mobster_creator_storage_reservation(upload_id) ON DELETE RESTRICT,
    bucket_name TEXT NOT NULL CHECK (bucket_name ~ '^[A-Za-z0-9-]{3,63}$'),
    provider_bucket_id TEXT NOT NULL CHECK (length(provider_bucket_id) BETWEEN 1 AND 512),
    mime_type TEXT NOT NULL CHECK (length(mime_type) BETWEEN 3 AND 255),
    state TEXT NOT NULL DEFAULT 'initiating'
        CHECK (state IN ('initiating','created','recovery_required')),
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CHECK (expires_at > created_at)
);
CREATE INDEX creator_multipart_intent_recovery_idx
    ON mobster_creator_multipart_intent(updated_at)
    WHERE state IN ('initiating','recovery_required');
