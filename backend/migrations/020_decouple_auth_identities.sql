-- Additive identity/profile split. Legacy tables remain intact during client migration.
CREATE TABLE mobster_user_profile (
    account_id UUID PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    username VARCHAR(30) NOT NULL UNIQUE,
    username_claimed BOOLEAN NOT NULL DEFAULT FALSE,
    display_name VARCHAR(100),
    bio VARCHAR(500) NOT NULL DEFAULT '',
    avatar_url TEXT,
    primary_email VARCHAR(255),
    email_verified BOOLEAN NOT NULL DEFAULT FALSE,
    phone_number VARCHAR(20),
    phone_verified BOOLEAN NOT NULL DEFAULT FALSE,
    address JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mobster_user_profile_username_format CHECK (username = lower(username) AND username ~ '^[a-z0-9_]{3,30}$'),
    CONSTRAINT mobster_user_profile_email_verified CHECK (NOT email_verified OR primary_email IS NOT NULL),
    CONSTRAINT mobster_user_profile_phone_verified CHECK (NOT phone_verified OR phone_number IS NOT NULL),
    CONSTRAINT mobster_user_profile_avatar_url CHECK (avatar_url IS NULL OR (length(avatar_url) <= 2048 AND avatar_url ~ '^https://'))
);
CREATE UNIQUE INDEX mobster_user_profile_email_ci_uq
    ON mobster_user_profile (lower(primary_email)) WHERE primary_email IS NOT NULL;
CREATE UNIQUE INDEX mobster_user_profile_phone_uq
    ON mobster_user_profile (phone_number) WHERE phone_number IS NOT NULL;

CREATE TABLE mobster_auth_identity (
    identity_id UUID PRIMARY KEY,
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    provider VARCHAR(30) NOT NULL,
    provider_user_id TEXT NOT NULL,
    credential_data JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mobster_auth_identity_provider CHECK (provider IN ('firebase_legacy', 'passkey', 'password')),
    CONSTRAINT mobster_auth_identity_provider_user_id CHECK (length(provider_user_id) BETWEEN 1 AND 2048),
    CONSTRAINT mobster_auth_identity_provider_user_uq UNIQUE (provider, provider_user_id)
);
CREATE INDEX mobster_auth_identity_account_idx
    ON mobster_auth_identity (account_id, created_at);

CREATE TABLE mobster_password_credential (
    account_id UUID PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT mobster_password_credential_hash_length CHECK (length(password_hash) BETWEEN 20 AND 1024)
);

INSERT INTO mobster_user_profile (
    account_id, username, username_claimed, display_name, bio, avatar_url,
    primary_email, email_verified, created_at, updated_at
)
SELECT account_id, username, NOT (username LIKE 'm\_%' ESCAPE '\'),
       NULLIF(display_name, ''), bio, avatar_url,
       recovery_email, recovery_email_verified_at IS NOT NULL,
       created_at, updated_at
FROM fluxhub_account
ON CONFLICT (account_id) DO NOTHING;

INSERT INTO mobster_auth_identity (identity_id, account_id, provider, provider_user_id, credential_data, created_at)
SELECT gen_random_uuid(), firebase_uid_account.account_id, 'firebase_legacy',
       firebase_uid_account.firebase_uid, NULL, firebase_uid_account.created_at
FROM mobster_firebase_identity AS firebase_uid_account
ON CONFLICT (provider, provider_user_id) DO NOTHING;

INSERT INTO mobster_auth_identity (identity_id, account_id, provider, provider_user_id, credential_data, created_at)
SELECT gen_random_uuid(), account_id, 'passkey',
       translate(replace(rtrim(encode(credential_id, 'base64'), '='), E'\n', ''), '+/', '-_'),
       jsonb_build_object('credentialStorage', 'fluxhub_passkey_credential'),
       created_at
FROM fluxhub_passkey_credential
ON CONFLICT (provider, provider_user_id) DO NOTHING;

INSERT INTO mobster_password_credential (account_id, password_hash, created_at, updated_at)
SELECT account_id, password_hash, created_at, updated_at
FROM fluxhub_account
WHERE password_hash IS NOT NULL
ON CONFLICT (account_id) DO NOTHING;

INSERT INTO mobster_auth_identity (identity_id, account_id, provider, provider_user_id, credential_data, created_at)
SELECT gen_random_uuid(), account_id, 'password', account_id::text,
       jsonb_build_object('credentialStorage', 'mobster_password_credential'),
       created_at
FROM mobster_password_credential
ON CONFLICT (provider, provider_user_id) DO NOTHING;
