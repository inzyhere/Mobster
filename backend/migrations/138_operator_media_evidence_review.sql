-- A server-prepared range is not a human decision. Store just its identity
-- and bytes prepared; confirmation is a separate exact-action step-up.
ALTER TABLE mobster_operator_media_grant
 ADD COLUMN prepared_bytes bigint NOT NULL DEFAULT 0,
 ADD COLUMN last_ready_range_id uuid,
 ADD CONSTRAINT operator_media_prepared_bound CHECK(prepared_bytes BETWEEN 0 AND reserved_bytes),
 ADD CONSTRAINT operator_media_prepared_shape CHECK((prepared_bytes=0)=(last_ready_range_id IS NULL));

CREATE TABLE mobster_operator_media_review (
 case_id uuid NOT NULL REFERENCES mobster_content_report(report_id) ON DELETE CASCADE,
 session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
 revision bigint NOT NULL CHECK(revision>=0),
 grant_id uuid NOT NULL REFERENCES mobster_operator_media_grant(grant_id) ON DELETE CASCADE,
 range_id uuid NOT NULL,
 snapshot_digest bytea NOT NULL CHECK(octet_length(snapshot_digest)=32),
 prepared_bytes bigint NOT NULL CHECK(prepared_bytes BETWEEN 1 AND 67108864),
 confirmed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL,
 PRIMARY KEY(case_id,session_id,revision),
 CHECK(expires_at>confirmed_at AND expires_at<=confirmed_at+interval '5 minutes')
);
CREATE INDEX mobster_operator_media_review_expiry ON mobster_operator_media_review(expires_at);
REVOKE ALL ON mobster_operator_media_review FROM PUBLIC;
-- Historical text_digest column is now a tagged evidence digest. Existing
-- holds are still text; media holds cannot refer to comment attachments.
ALTER TABLE mobster_operator_hold ADD COLUMN evidence_kind text NOT NULL DEFAULT 'text'
 CHECK(evidence_kind IN ('text','media'));
ALTER TABLE mobster_operator_hold ADD CONSTRAINT operator_hold_media_shape CHECK(evidence_kind<>'media' OR comment_id IS NULL);

ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision','operations_read',
 'case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed'));
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_case_shape;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_case_shape CHECK (
 (event_type IN ('case_read','case_triage','case_evidence','case_decision','case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed')
  AND outcome='success' AND case_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('case_read','case_triage','case_evidence','case_decision','case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed') AND outcome='success') AND case_id IS NULL));
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_media_shape;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_media_shape CHECK (
 (event_type='case_media_grant' AND outcome='success' AND media_grant_id IS NOT NULL
    AND media_range_id IS NULL AND media_first IS NULL AND media_last IS NULL)
 OR (event_type='case_media_review_confirmed' AND outcome='success' AND media_grant_id IS NOT NULL
    AND media_range_id IS NOT NULL AND media_first IS NULL AND media_last IS NULL AND actor_id IS NOT NULL AND session_id IS NOT NULL)
 OR (event_type IN ('case_media_range_reserved','case_media_range_ready')
    AND (outcome='success' OR event_type='case_media_range_ready')
    AND media_grant_id IS NOT NULL AND media_range_id IS NOT NULL AND media_first IS NOT NULL AND media_last IS NOT NULL
    AND media_first>=0 AND media_last>=media_first AND media_last-media_first<2097152
    AND actor_id IS NOT NULL AND session_id IS NOT NULL)
 OR (NOT(event_type IN ('case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed') AND outcome='success')
    AND NOT(event_type='case_media_range_ready' AND media_range_id IS NOT NULL)
    AND media_grant_id IS NULL AND media_range_id IS NULL AND media_first IS NULL AND media_last IS NULL));
