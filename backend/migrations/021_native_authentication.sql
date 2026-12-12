ALTER TABLE fluxhub_passkey_challenge DROP CONSTRAINT fluxhub_passkey_challenge_purpose_check;
ALTER TABLE fluxhub_passkey_challenge ADD CHECK (
    purpose IN ('registration', 'authentication', 'reauthentication', 'signup', 'migration')
);
ALTER TABLE fluxhub_auth_session ADD COLUMN step_up_at TIMESTAMPTZ;
ALTER TABLE mobster_firebase_identity ADD COLUMN migrated_at TIMESTAMPTZ;

-- The previous signup endpoint issued sessions before first-passkey verification.
UPDATE fluxhub_auth_session s SET revoked_at = now()
FROM fluxhub_account a
WHERE a.account_id = s.account_id AND s.revoked_at IS NULL AND a.password_hash IS NULL
AND NOT EXISTS (SELECT 1 FROM fluxhub_passkey_credential c WHERE c.account_id = a.account_id AND c.revoked_at IS NULL);

-- Preserve password changes made by older servers since migration 020.
INSERT INTO mobster_password_credential(account_id, password_hash)
SELECT account_id, password_hash FROM fluxhub_account WHERE password_hash IS NOT NULL
ON CONFLICT (account_id) DO UPDATE SET password_hash = excluded.password_hash;
UPDATE fluxhub_account SET password_hash = NULL WHERE password_hash IS NOT NULL;

ALTER TABLE mobster_user_profile ALTER COLUMN username TYPE varchar(32);
ALTER TABLE mobster_user_profile DROP CONSTRAINT mobster_user_profile_username_format;
ALTER TABLE mobster_user_profile ADD CHECK (username ~ '^[a-z0-9_]{3,32}$');

-- Keep profile changes from existing clients visible during their migration.
CREATE FUNCTION mobster_sync_public_profile() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO mobster_user_profile(account_id, username, username_claimed, display_name, bio, avatar_url)
    VALUES (NEW.account_id, NEW.username, left(NEW.username, 2) <> 'm_', NULLIF(NEW.display_name, ''), NEW.bio, NEW.avatar_url)
    ON CONFLICT (account_id) DO UPDATE SET username = excluded.username, username_claimed = excluded.username_claimed,
        display_name = excluded.display_name, bio = excluded.bio, avatar_url = excluded.avatar_url, updated_at = now();
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_profile_changed AFTER INSERT OR UPDATE OF username, display_name, bio, avatar_url
ON fluxhub_account FOR EACH ROW EXECUTE FUNCTION mobster_sync_public_profile();
INSERT INTO mobster_user_profile(account_id, username, username_claimed, display_name, bio, avatar_url)
SELECT account_id, username, left(username, 2) <> 'm_', NULLIF(display_name, ''), bio, avatar_url FROM fluxhub_account
ON CONFLICT (account_id) DO UPDATE SET username = excluded.username, username_claimed = excluded.username_claimed,
    display_name = excluded.display_name, bio = excluded.bio, avatar_url = excluded.avatar_url;

CREATE FUNCTION mobster_index_credential() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    subject text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM mobster_auth_identity WHERE provider = 'password' AND account_id = OLD.account_id;
        RETURN OLD;
    END IF;
    IF TG_ARGV[0] = 'passkey' THEN
        subject := translate(replace(rtrim(encode(NEW.credential_id, 'base64'), '='), chr(10), ''), '+/', '-_');
        IF NEW.revoked_at IS NOT NULL THEN
            DELETE FROM mobster_auth_identity WHERE provider = 'passkey' AND provider_user_id = subject;
            RETURN NEW;
        END IF;
    ELSIF TG_ARGV[0] = 'firebase_legacy' THEN
        subject := NEW.firebase_uid;
    ELSE
        subject := NEW.account_id::text;
    END IF;
    INSERT INTO mobster_auth_identity(identity_id, account_id, provider, provider_user_id)
    VALUES (gen_random_uuid(), NEW.account_id, TG_ARGV[0], subject)
    ON CONFLICT (provider, provider_user_id) DO NOTHING;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_index_passkey AFTER INSERT OR UPDATE OF revoked_at ON fluxhub_passkey_credential
FOR EACH ROW EXECUTE FUNCTION mobster_index_credential('passkey');
CREATE TRIGGER mobster_index_password AFTER INSERT OR DELETE ON mobster_password_credential
FOR EACH ROW EXECUTE FUNCTION mobster_index_credential('password');
CREATE TRIGGER mobster_index_legacy AFTER INSERT ON mobster_firebase_identity
FOR EACH ROW EXECUTE FUNCTION mobster_index_credential('firebase_legacy');

INSERT INTO mobster_auth_identity(identity_id, account_id, provider, provider_user_id)
SELECT gen_random_uuid(), account_id, 'password', account_id::text FROM mobster_password_credential
UNION ALL SELECT gen_random_uuid(), account_id, 'firebase_legacy', firebase_uid FROM mobster_firebase_identity
UNION ALL SELECT gen_random_uuid(), account_id, 'passkey',
    translate(replace(rtrim(encode(credential_id, 'base64'), '='), chr(10), ''), '+/', '-_')
    FROM fluxhub_passkey_credential WHERE revoked_at IS NULL
ON CONFLICT (provider, provider_user_id) DO NOTHING;
DELETE FROM mobster_auth_identity i USING fluxhub_passkey_credential c
WHERE i.provider = 'passkey' AND c.revoked_at IS NOT NULL AND i.provider_user_id =
    translate(replace(rtrim(encode(c.credential_id, 'base64'), '='), chr(10), ''), '+/', '-_');
