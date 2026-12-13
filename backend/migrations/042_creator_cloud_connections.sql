-- Creator cloud authorization is separate from Mobster sign-in.
-- No upload routing or provider activation is enabled by this migration.
CREATE TABLE mobster_creator_cloud_attempt (
    state_digest CHAR(64) PRIMARY KEY CHECK (state_digest ~ '^[0-9a-f]{64}$'),
    owner_account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('cloudflare_r2')),
    sealed_verifier BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    UNIQUE (owner_account_id, provider),
    CHECK (expires_at > created_at)
);
CREATE INDEX mobster_creator_cloud_attempt_expiry ON mobster_creator_cloud_attempt(expires_at);

CREATE TABLE mobster_creator_cloud_connection (
    connection_id UUID PRIMARY KEY,
    owner_account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('cloudflare_r2','backblaze_b2')),
    provider_subject TEXT NOT NULL CHECK (length(provider_subject) BETWEEN 1 AND 512),
    sealed_credentials BYTEA,
    state TEXT NOT NULL DEFAULT 'authorized' CHECK (state IN ('authorized','revoked')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (owner_account_id, provider, provider_subject),
    CHECK ((state = 'authorized' AND sealed_credentials IS NOT NULL)
        OR (state = 'revoked' AND sealed_credentials IS NULL))
);
-- A cloud authorization is never sufficient proof of public delivery readiness.
