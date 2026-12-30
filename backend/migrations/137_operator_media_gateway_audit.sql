-- Record admission and response preparation independently. A prepared
-- response is not proof that the device received or watched the bytes.
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision','operations_read',
 'case_media_grant','case_media_range_reserved','case_media_range_ready'));
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_case_shape;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_case_shape CHECK (
 (event_type IN ('case_read','case_triage','case_evidence','case_decision','case_media_grant','case_media_range_reserved','case_media_range_ready')
   AND outcome='success' AND case_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('case_read','case_triage','case_evidence','case_decision','case_media_grant','case_media_range_reserved','case_media_range_ready') AND outcome='success') AND case_id IS NULL));
ALTER TABLE mobster_operator_audit ADD COLUMN media_grant_id uuid;
ALTER TABLE mobster_operator_audit ADD COLUMN media_range_id uuid;
ALTER TABLE mobster_operator_audit ADD COLUMN media_first bigint;
ALTER TABLE mobster_operator_audit ADD COLUMN media_last bigint;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_media_shape CHECK (
 (event_type='case_media_grant' AND outcome='success' AND media_grant_id IS NOT NULL
    AND media_range_id IS NULL AND media_first IS NULL AND media_last IS NULL)
 OR (event_type IN ('case_media_range_reserved','case_media_range_ready')
    AND (outcome='success' OR event_type='case_media_range_ready')
    AND media_grant_id IS NOT NULL AND media_range_id IS NOT NULL AND media_first IS NOT NULL AND media_last IS NOT NULL
    AND media_first>=0 AND media_last>=media_first AND media_last-media_first<2097152
    AND actor_id IS NOT NULL AND session_id IS NOT NULL)
 OR (NOT(event_type IN ('case_media_grant','case_media_range_reserved','case_media_range_ready') AND outcome='success')
    AND NOT(event_type='case_media_range_ready' AND media_range_id IS NOT NULL)
    AND media_grant_id IS NULL AND media_range_id IS NULL AND media_first IS NULL AND media_last IS NULL));
CREATE UNIQUE INDEX mobster_operator_media_audit_range_event ON mobster_operator_audit(media_range_id,event_type)
 WHERE media_range_id IS NOT NULL;
