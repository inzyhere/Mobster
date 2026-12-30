-- Operator-owned enrollment release gate; disabled on migration. Do not use
-- this as a condition for enforcing already-enrolled factors.
ALTER TABLE mobster_feature_activation DROP CONSTRAINT mobster_feature_activation_feature_check;
ALTER TABLE mobster_feature_activation ADD CONSTRAINT mobster_feature_activation_feature_check
 CHECK(feature IN ('stories','dm','private_enrollment','live','consumer_authenticator_enrollment'));
INSERT INTO mobster_feature_activation(feature) VALUES ('consumer_authenticator_enrollment');

ALTER TABLE mobster_factor_challenge DROP CONSTRAINT mobster_factor_challenge_kind_check;
ALTER TABLE mobster_factor_challenge ADD CONSTRAINT mobster_factor_challenge_kind_check
 CHECK(kind IN ('enroll','login','step_up','recovery','reset_enroll'));

-- A backup code yields only a separate restricted reset capability. Never
-- recognize this digest as an ordinary bearer or refresh token.
CREATE TABLE mobster_factor_reset_ticket (
    ticket_sha256 bytea PRIMARY KEY CHECK(octet_length(ticket_sha256)=32),
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK(expires_at>created_at)
);
CREATE INDEX mobster_factor_reset_expiry ON mobster_factor_reset_ticket(expires_at);
CREATE INDEX mobster_factor_reset_owner ON mobster_factor_reset_ticket(account_id,expires_at);
REVOKE ALL ON mobster_factor_reset_ticket FROM PUBLIC;
