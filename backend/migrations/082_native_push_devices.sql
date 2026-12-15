-- A native session owns at most one Android FCM registration.
-- No legacy Firebase identity or existing-token backfill.
CREATE TABLE mobster_push_device (
    session_id uuid PRIMARY KEY REFERENCES fluxhub_auth_session(session_id) ON DELETE CASCADE,
    binding_id uuid NOT NULL UNIQUE,
    registration_token text NOT NULL CHECK (length(registration_token) BETWEEN 1 AND 4096),
    registration_sha256 bytea NOT NULL UNIQUE CHECK (octet_length(registration_sha256)=32),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_registered_at timestamptz NOT NULL DEFAULT now()
);

-- Session logout, refresh replay and administrative revocations use the
-- same parent session state. Removing the binding is transactional.
CREATE FUNCTION mobster_push_session_revoked() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL THEN
        DELETE FROM mobster_push_device WHERE session_id=NEW.session_id;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_push_session_revoked
AFTER UPDATE OF revoked_at ON fluxhub_auth_session
FOR EACH ROW EXECUTE FUNCTION mobster_push_session_revoked();
