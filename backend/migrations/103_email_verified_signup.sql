-- Private, expiring verification state. Never persist raw email addresses/OTP codes.
CREATE TABLE mobster_email_signup_challenge (
    request_id uuid PRIMARY KEY,
    email_hmac bytea NOT NULL CHECK (octet_length(email_hmac) = 32),
    otp_hmac bytea NOT NULL CHECK (octet_length(otp_hmac) = 32),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '5 minutes',
    sent_at timestamptz,
    invalidated_at timestamptz,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    verified_at timestamptz
);
CREATE INDEX mobster_email_signup_send_rate
    ON mobster_email_signup_challenge (email_hmac, created_at DESC);

CREATE TABLE mobster_email_signup_ticket (
    ticket_id uuid PRIMARY KEY,
    token_sha256 bytea NOT NULL UNIQUE CHECK (octet_length(token_sha256) = 32),
    email_hmac bytea NOT NULL CHECK (octet_length(email_hmac) = 32),
    request_id uuid UNIQUE NOT NULL REFERENCES mobster_email_signup_challenge(request_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '15 minutes',
    consumed_at timestamptz
);
-- One email identity for each account and only one account for each email.
-- Retain the binding for inactive accounts, release only on actual deletion.
CREATE TABLE mobster_verified_account_email (
    account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    email_hmac bytea NOT NULL UNIQUE CHECK (octet_length(email_hmac) = 32),
    verified_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE fluxhub_passkey_challenge ADD COLUMN email_signup_ticket_id uuid
    REFERENCES mobster_email_signup_ticket(ticket_id) ON DELETE CASCADE;
CREATE INDEX mobster_email_signup_challenge_expiry ON mobster_email_signup_challenge (created_at);

