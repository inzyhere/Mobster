-- Private, expiring verification state. Never persist raw phone numbers/OTP codes.
CREATE TABLE mobster_phone_signup_challenge (
    request_id uuid PRIMARY KEY,
    phone_hmac bytea NOT NULL CHECK (octet_length(phone_hmac) = 32),
    otp_hmac bytea NOT NULL CHECK (octet_length(otp_hmac) = 32),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '5 minutes',
    sent_at timestamptz,
    invalidated_at timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    verified_at timestamptz
);
CREATE INDEX mobster_phone_signup_send_rate
    ON mobster_phone_signup_challenge (phone_hmac, created_at DESC);

CREATE TABLE mobster_phone_signup_ticket (
    ticket_id uuid PRIMARY KEY,
    token_sha256 bytea NOT NULL UNIQUE CHECK (octet_length(token_sha256) = 32),
    phone_hmac bytea NOT NULL CHECK (octet_length(phone_hmac) = 32),
    request_id uuid UNIQUE NOT NULL REFERENCES mobster_phone_signup_challenge(request_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '15 minutes',
    consumed_at timestamptz
);
-- One phone identity for each account and only one account for each phone.
-- Retain the binding for inactive accounts, release only on actual deletion.
CREATE TABLE mobster_verified_account_phone (
    account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    phone_hmac bytea NOT NULL UNIQUE CHECK (octet_length(phone_hmac) = 32),
    verified_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE fluxhub_passkey_challenge ADD COLUMN signup_ticket_id uuid
    REFERENCES mobster_phone_signup_ticket(ticket_id) ON DELETE CASCADE;
CREATE INDEX mobster_phone_signup_challenge_expiry ON mobster_phone_signup_challenge (created_at);

-- Bounded private onboarding draft. No publication or public avatar grant.
-- FK deletion cleans up the payload atomically with account deletion.
CREATE TABLE mobster_profile_photo_draft (
    account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    jpeg bytea NOT NULL CHECK (octet_length(jpeg) BETWEEN 1 AND 32768),
    updated_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '30 days'
);
CREATE INDEX mobster_profile_photo_expiry ON mobster_profile_photo_draft(expires_at);
