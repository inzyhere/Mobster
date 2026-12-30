-- Add an aggregate-only read audit event. No row identifiers or query text.
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision','operations_read'));
CREATE INDEX mobster_moderation_notice_pending_idx ON mobster_moderation_notice_outbox(created_at,notice_id)
 WHERE state='pending';
