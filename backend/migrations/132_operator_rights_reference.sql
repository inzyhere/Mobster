-- Exact-hash reference registry for Mobster's own verified uploads with a
-- pre-existing independent accepted rights declaration. No external media
-- retrieval, no automatic claim or removal based on a fingerprint.
CREATE TABLE mobster_rights_reference (
 reference_id uuid PRIMARY KEY,
 content_id uuid NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
 declaration_id uuid NOT NULL REFERENCES content_asset_rights_declaration(declaration_id) ON DELETE CASCADE,
 source_sha256 char(64) NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 source_version text NOT NULL CHECK(length(source_version) BETWEEN 1 AND 512),
 media_type text NOT NULL CHECK(media_type IN ('image','audio','video')),
 territory text NOT NULL CHECK(territory='WORLD' OR territory ~ '^[A-Z]{2}$'),
 valid_from date NOT NULL,
 valid_until date NOT NULL,
 proof_sha256 bytea NOT NULL CHECK(octet_length(proof_sha256)=32),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','approved','retired')),
 revision bigint NOT NULL DEFAULT 1 CHECK(revision>0),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(valid_until>valid_from AND valid_until-valid_from<=1830)
);
CREATE UNIQUE INDEX mobster_rights_one_live_asset_territory ON mobster_rights_reference(content_id,territory)
 WHERE state IN ('pending','approved');
CREATE UNIQUE INDEX mobster_rights_one_approved_digest_territory ON mobster_rights_reference(source_sha256,territory)
 WHERE state='approved';
CREATE INDEX mobster_rights_reference_state_idx ON mobster_rights_reference(state,reference_id);
CREATE INDEX mobster_verified_upload_sha_idx ON fluxhub_upload_session(verified_sha256,content_id)
 WHERE state='verified' AND verified_sha256 IS NOT NULL AND content_id IS NOT NULL;
CREATE TABLE mobster_operator_rights_event (
 event_id uuid PRIMARY KEY,
 reference_id uuid NOT NULL,
 revision bigint NOT NULL CHECK(revision>0),
 actor_id uuid NOT NULL,
 session_id uuid NOT NULL,
 action text NOT NULL CHECK(action IN ('register','approve','retire')),
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(reference_id,revision)
);
CREATE TRIGGER mobster_operator_rights_event_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_operator_rights_event
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();
REVOKE ALL ON mobster_rights_reference,mobster_operator_rights_event FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
 FOR grantee_name IN
   SELECT DISTINCT r.rolname FROM pg_catalog.pg_class t
   CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
   JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
   WHERE t.oid='mobster_operator_rights_event'::regclass AND a.grantee<>t.relowner
 LOOP
   EXECUTE format('REVOKE ALL ON TABLE mobster_operator_rights_event FROM %I CASCADE',grantee_name);
 END LOOP;
END $$;
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD COLUMN reference_id uuid;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
                'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read',
                'case_triage','case_evidence','case_decision','reference_list','reference_read','reference_register',
                'reference_action','reference_matches'));
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_reference_shape CHECK (
 (event_type IN ('reference_read','reference_register','reference_action','reference_matches') AND outcome='success'
   AND reference_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('reference_read','reference_register','reference_action','reference_matches') AND outcome='success') AND reference_id IS NULL));
