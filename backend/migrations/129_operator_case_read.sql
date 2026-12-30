-- Owner moderation queue; reports remain the consumer submission source.
-- Case metadata is additive and never makes a hidden report's evidence visible.
CREATE TABLE mobster_operator_case (
    case_id uuid PRIMARY KEY REFERENCES mobster_content_report(report_id) ON DELETE CASCADE,
    revision bigint NOT NULL DEFAULT 1 CHECK(revision>0),
    priority text NOT NULL DEFAULT 'normal' CHECK(priority IN ('normal','high','urgent')),
    triage_state text NOT NULL DEFAULT 'open' CHECK(triage_state IN ('open','in_review','closed')),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON mobster_operator_case FROM PUBLIC;
CREATE INDEX mobster_content_report_state_recent_idx ON mobster_content_report(state,created_at,report_id);
CREATE INDEX mobster_operator_case_priority_idx ON mobster_operator_case(priority,updated_at,case_id);
-- Bounded aggregate probes can use these partial indexes; avoid exact full
-- counts and expensive public feed scans from an operator dashboard.
CREATE INDEX mobster_operator_safety_backlog_idx ON content_item(created_at,content_id)
 WHERE source_type='catalogue_asset' AND deleted_at IS NULL AND publication_state='draft'
   AND safety_state IN ('pending','failed','quarantined','stale');
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD COLUMN case_id uuid;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
                'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read'));
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_case_shape CHECK (
 (event_type='case_read' AND outcome='success' AND case_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type='case_read' AND outcome='success') AND case_id IS NULL));
