-- Session/revision-bound internal evidence entitlement. No URL, provider key,
-- raw media, bearer token or external recording is persisted.
CREATE TABLE mobster_operator_media_grant (
 grant_id uuid PRIMARY KEY,
 case_id uuid NOT NULL REFERENCES mobster_content_report(report_id) ON DELETE CASCADE,
 session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
 revision bigint NOT NULL CHECK(revision>=0),
 content_id uuid NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
 snapshot_digest bytea NOT NULL CHECK(octet_length(snapshot_digest)=32),
 reserved_bytes bigint NOT NULL DEFAULT 0 CHECK(reserved_bytes BETWEEN 0 AND 67108864),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL,
 revoked_at timestamptz,
 CHECK(expires_at>created_at AND expires_at<=created_at+interval '5 minutes'),
 CHECK(revoked_at IS NULL OR revoked_at>=created_at)
);
CREATE UNIQUE INDEX mobster_operator_media_one_grant ON mobster_operator_media_grant(session_id,case_id)
 WHERE revoked_at IS NULL;
CREATE INDEX mobster_operator_media_expiry ON mobster_operator_media_grant(expires_at);
REVOKE ALL ON mobster_operator_media_grant FROM PUBLIC;
-- No HTTP byte-delivery route in this migration. Scoped grants and runtime
-- privileges must remain disabled until the gateway and audit are verified.
