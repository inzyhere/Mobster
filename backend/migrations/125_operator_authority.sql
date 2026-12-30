-- Independent operator authority. Empty by design: no username, email, consumer
-- role or existing bearer can bootstrap administrator access. The migration
-- owner must provision verified immutable subject, separate RP credential and
-- device public key offline; runtime grants SELECT only on authority.
CREATE TABLE mobster_operator_authority (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    account_id uuid NOT NULL UNIQUE REFERENCES fluxhub_account(account_id) ON DELETE RESTRICT,
    generation bigint NOT NULL CHECK (generation > 0),
    enabled boolean NOT NULL DEFAULT false,
    rp_id text NOT NULL CHECK (length(rp_id) BETWEEN 1 AND 253),
    origin text NOT NULL CHECK (length(origin) BETWEEN 9 AND 2048),
    credential_id bytea NOT NULL UNIQUE CHECK (octet_length(credential_id) BETWEEN 16 AND 1024),
    credential_public_key bytea NOT NULL CHECK (octet_length(credential_public_key) BETWEEN 32 AND 4096),
    device_id uuid NOT NULL UNIQUE,
    device_public_key bytea NOT NULL CHECK (octet_length(device_public_key) BETWEEN 64 AND 256),
    provisioned_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    change_ref text NOT NULL CHECK (length(btrim(change_ref)) BETWEEN 1 AND 256)
);
REVOKE ALL ON mobster_operator_authority FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
    FOR grantee_name IN
        SELECT DISTINCT r.rolname
        FROM pg_catalog.pg_class t
        CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
        JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
        WHERE t.oid='mobster_operator_authority'::regclass AND a.grantee<>t.relowner
    LOOP
        EXECUTE format('REVOKE ALL ON TABLE mobster_operator_authority FROM %I CASCADE',grantee_name);
    END LOOP;
END $$;
COMMENT ON TABLE mobster_operator_authority IS 'Offline-only singleton owner, independently verified RP/device. Restricted runtime grant SELECT only; never grant writes or ownership.';

-- Runtime state cannot confer authority. Every use must join the enabled
-- authority and verify generation, subject, factor and device again.
CREATE TABLE mobster_operator_credential_state (
    account_id uuid PRIMARY KEY REFERENCES mobster_operator_authority(account_id) ON DELETE CASCADE,
    generation bigint NOT NULL CHECK (generation > 0),
    sign_count bigint NOT NULL DEFAULT 0 CHECK (sign_count BETWEEN 0 AND 4294967295)
);
CREATE TABLE mobster_operator_session (
    session_id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES mobster_operator_authority(account_id) ON DELETE CASCADE,
    generation bigint NOT NULL CHECK (generation > 0),
    device_id uuid NOT NULL,
    access_sha256 bytea NOT NULL UNIQUE CHECK (octet_length(access_sha256)=32),
    refresh_sha256 bytea NOT NULL UNIQUE CHECK (octet_length(refresh_sha256)=32),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    absolute_expires_at timestamptz NOT NULL,
    access_expires_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    revoked_at timestamptz,
    CHECK (absolute_expires_at>created_at AND absolute_expires_at<=created_at+interval '8 hours'),
    CHECK (access_expires_at<=absolute_expires_at),
    CHECK (last_seen_at>=created_at)
);
CREATE INDEX mobster_operator_session_expiry ON mobster_operator_session(absolute_expires_at);
-- Retain spent refresh digests until absolute expiry to detect replay and
-- revoke the entire family; never persist plaintext session credentials.
CREATE TABLE mobster_operator_spent_refresh (
    refresh_sha256 bytea PRIMARY KEY CHECK (octet_length(refresh_sha256)=32),
    session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
    consumed_at timestamptz NOT NULL DEFAULT statement_timestamp()
);
CREATE TABLE mobster_operator_proof_challenge (
    challenge_sha256 bytea PRIMARY KEY CHECK (octet_length(challenge_sha256)=32),
    account_id uuid NOT NULL REFERENCES mobster_operator_authority(account_id) ON DELETE CASCADE,
    generation bigint NOT NULL CHECK (generation > 0),
    device_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('login','request','refresh','step_up')),
    session_id uuid REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
    -- For scoped requests, SHA256 of exact method, target and payload digest.
    context_sha256 bytea NOT NULL CHECK (octet_length(context_sha256)=32),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK (expires_at>created_at AND expires_at<=created_at+interval '3 minutes'),
    CHECK ((kind='login' AND session_id IS NULL) OR (kind<>'login' AND session_id IS NOT NULL))
);
CREATE INDEX mobster_operator_challenge_expiry ON mobster_operator_proof_challenge(expires_at);
CREATE TABLE mobster_operator_step_up (
    receipt_sha256 bytea PRIMARY KEY CHECK (octet_length(receipt_sha256)=32),
    session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
    action_sha256 bytea NOT NULL CHECK (octet_length(action_sha256)=32),
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    CHECK (expires_at>created_at AND expires_at<=created_at+interval '3 minutes')
);
CREATE INDEX mobster_operator_step_expiry ON mobster_operator_step_up(expires_at);
REVOKE ALL ON mobster_operator_credential_state, mobster_operator_session, mobster_operator_spent_refresh,
    mobster_operator_proof_challenge, mobster_operator_step_up FROM PUBLIC;
