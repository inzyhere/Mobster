"""Read-only identity migration diagnostics. No identifiers, passwords or hashes are returned."""
from .migrations import migration_status


def auth_schema_status(connection):
    status = migration_status(connection)
    pending = set(status["pending"])
    if status["unknown"] or status["checksumMismatch"] or any(v < 20 for v in pending):
        return {"ready": False, "phase": "ledger_review_required"}
    with connection.cursor() as cur:
        if 20 in pending:
            cur.execute("""SELECT
                count(*) AS accounts,
                count(*) FILTER (WHERE username !~ '^[a-z0-9_]{3,30}$') AS incompatible_usernames,
                count(*) FILTER (WHERE length(recovery_email) > 255) AS oversized_emails,
                count(*) FILTER (WHERE length(display_name) > 100 OR length(bio) > 500) AS oversized_profiles,
                count(*) FILTER (WHERE avatar_url IS NOT NULL AND
                    (length(avatar_url)>2048 OR avatar_url !~ '^https://')) AS incompatible_avatars,
                (SELECT count(*) FROM (SELECT lower(recovery_email) FROM fluxhub_account
                    WHERE recovery_email IS NOT NULL GROUP BY lower(recovery_email)
                    HAVING count(*)>1) d) AS duplicate_email_groups,
                count(*) FILTER (WHERE password_hash IS NOT NULL) AS legacy_password_accounts,
                (SELECT count(*) FROM fluxhub_auth_session s JOIN fluxhub_account a USING(account_id)
                    WHERE s.revoked_at IS NULL AND a.password_hash IS NULL
                    AND NOT EXISTS (SELECT 1 FROM fluxhub_passkey_credential c
                        WHERE c.account_id=a.account_id AND c.revoked_at IS NULL)) AS sessions_to_revoke
                FROM fluxhub_account""")
            row = tuple(map(int, cur.fetchone()))
            return {"ready": False, "phase": "pre_migration",
                    "accounts": row[0], "profileConflicts": sum(row[1:6]),
                    "legacyPasswordAccounts": row[6],
                    "sessionsToRevoke": row[7],
                    "legacyLedgerUnchecked": status["unchecked"],
                    "nativeAuthMigrationApplied": False}
        if 21 in pending:
            return {"ready": False, "phase": "identity_split_only",
                    "nativeAuthMigrationApplied": False}
        cur.execute("""SELECT
            (SELECT count(*) FROM fluxhub_account a LEFT JOIN mobster_user_profile p USING(account_id)
                WHERE p.account_id IS NULL OR p.username IS DISTINCT FROM a.username
                OR p.display_name IS DISTINCT FROM NULLIF(a.display_name,'')
                OR p.bio IS DISTINCT FROM a.bio OR p.avatar_url IS DISTINCT FROM a.avatar_url),
            (SELECT count(*) FROM fluxhub_account WHERE password_hash IS NOT NULL),
            (SELECT count(*) FROM mobster_password_credential p WHERE NOT EXISTS (
                SELECT 1 FROM mobster_auth_identity i WHERE i.provider='password'
                AND i.account_id=p.account_id AND i.provider_user_id=p.account_id::text)),
            (SELECT count(*) FROM fluxhub_passkey_credential c WHERE c.revoked_at IS NULL
                AND NOT EXISTS (SELECT 1 FROM mobster_auth_identity i WHERE i.provider='passkey'
                AND i.account_id=c.account_id AND i.provider_user_id=
                translate(replace(rtrim(encode(c.credential_id,'base64'),'='),chr(10),''),'+/','-_'))),
            (SELECT count(*) FROM mobster_firebase_identity f WHERE NOT EXISTS (
                SELECT 1 FROM mobster_auth_identity i WHERE i.provider='firebase_legacy'
                AND i.account_id=f.account_id AND i.provider_user_id=f.firebase_uid))""")
        row = tuple(map(int, cur.fetchone()))
    return {"ready": status["ready"] and not any(row), "phase": "native_integrity",
            "profileMismatches": row[0], "legacyPasswordCopies": row[1],
            "missingPasswordIdentities": row[2], "missingPasskeyIdentities": row[3],
            "missingLegacyIdentities": row[4], "nativeAuthMigrationApplied": True}
