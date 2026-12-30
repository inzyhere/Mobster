-- Native authenticator storage foundation. No factor or owner is enrolled by
-- this migration. Production enrollment MUST remain disabled until every
-- primary, refresh, recovery and legacy issuance path enforces factor proof.
CREATE TABLE mobster_auth_factor (
    factor_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('consumer','operator')),
    state text NOT NULL CHECK (state IN ('pending','active','revoked')),
    key_id text NOT NULL CHECK (length(key_id) BETWEEN 1 AND 64),
    seed_nonce bytea NOT NULL CHECK (octet_length(seed_nonce)=12),
    seed_ciphertext bytea NOT NULL CHECK (octet_length(seed_ciphertext)=36),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    pending_expires_at timestamptz NOT NULL,
    activated_at timestamptz,
    revoked_at timestamptz,
    last_step bigint NOT NULL DEFAULT -1 CHECK (last_step>=-1),
    UNIQUE (factor_id, account_id, purpose),
    CHECK (pending_expires_at>created_at),
    CHECK ((state='pending' AND activated_at IS NULL AND revoked_at IS NULL)
        OR (state='active' AND activated_at IS NOT NULL AND revoked_at IS NULL)
        OR (state='revoked' AND revoked_at IS NOT NULL))
);
CREATE UNIQUE INDEX mobster_factor_one_active ON mobster_auth_factor(account_id,purpose)
    WHERE state='active';
CREATE UNIQUE INDEX mobster_factor_one_pending ON mobster_auth_factor(account_id,purpose)
    WHERE state='pending';

CREATE TABLE mobster_factor_challenge (
    challenge_sha256 bytea PRIMARY KEY CHECK (octet_length(challenge_sha256)=32),
    factor_id uuid NOT NULL,
    account_id uuid NOT NULL,
    purpose text NOT NULL CHECK (purpose IN ('consumer','operator')),
    kind text NOT NULL CHECK (kind IN ('enroll','login','step_up','recovery')),
    -- SHA256 of a server-issued primary/session binding, never a client UID.
    binding_sha256 bytea NOT NULL CHECK (octet_length(binding_sha256)=32),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    FOREIGN KEY (factor_id,account_id,purpose)
      REFERENCES mobster_auth_factor(factor_id,account_id,purpose) ON DELETE CASCADE,
    CHECK (expires_at>created_at)
);
CREATE INDEX mobster_factor_challenge_expiry ON mobster_factor_challenge(expires_at);
CREATE INDEX mobster_factor_challenge_subject ON mobster_factor_challenge(account_id,purpose,expires_at);

-- A new primary challenge cannot reset the shared subject+purpose attempt
-- budget. This is deliberately separate from untrusted address rate limits.
CREATE TABLE mobster_factor_attempt_budget (
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('consumer','operator')),
    window_start timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 10),
    PRIMARY KEY (account_id,purpose)
);

CREATE TABLE mobster_factor_recovery_code (
    factor_id uuid NOT NULL REFERENCES mobster_auth_factor(factor_id) ON DELETE CASCADE,
    slot smallint NOT NULL CHECK (slot BETWEEN 0 AND 9),
    salt bytea NOT NULL CHECK (octet_length(salt)=16),
    digest bytea NOT NULL CHECK (octet_length(digest)=32),
    consumed_at timestamptz,
    PRIMARY KEY(factor_id,slot)
);
REVOKE ALL ON mobster_auth_factor, mobster_factor_challenge,
    mobster_factor_attempt_budget, mobster_factor_recovery_code FROM PUBLIC;
