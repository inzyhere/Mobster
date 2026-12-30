-- Bind a native access/refresh family to the active factor used to issue it.
-- Existing sessions have NULL, and accounts with no active factor retain the
-- existing contract. Once enrolled, legacy/unassured sessions are rejected.
ALTER TABLE fluxhub_auth_session
 ADD COLUMN consumer_factor_id uuid REFERENCES mobster_auth_factor(factor_id) ON DELETE SET NULL;

ALTER TABLE mobster_factor_challenge ADD COLUMN proof_verified_at timestamptz;
ALTER TABLE mobster_factor_challenge ADD COLUMN session_issued_at timestamptz;
ALTER TABLE mobster_factor_challenge ADD CONSTRAINT factor_login_receipt_once
 CHECK (session_issued_at IS NULL OR (kind='login' AND purpose='consumer'
        AND consumed_at IS NOT NULL AND proof_verified_at IS NOT NULL
        AND session_issued_at>=proof_verified_at));

ALTER TABLE fluxhub_auth_audit_event DROP CONSTRAINT fluxhub_auth_audit_event_event_type_check;
ALTER TABLE fluxhub_auth_audit_event ADD CONSTRAINT fluxhub_auth_audit_event_event_type_check
 CHECK (event_type IN (
    'account_created','password_login_succeeded','password_login_failed',
    'passkey_registered','passkey_login_succeeded','passkey_login_failed',
    'session_refreshed','session_revoked','refresh_reuse_detected',
    'recovery_email_requested','recovery_email_verified','account_recovery_completed',
    'credential_changed','authenticator_login_succeeded'
 ));

-- Same assurance predicate for native HTTP, realtime, private grants,
-- account confirmation and refresh. No extra request or DB transaction.
CREATE FUNCTION mobster_consumer_session_assured(p_account uuid,p_factor uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT NOT EXISTS (SELECT FROM mobster_auth_factor f
       WHERE f.account_id=p_account AND f.purpose='consumer' AND f.state='active'
       AND f.factor_id IS DISTINCT FROM p_factor)
$$;
