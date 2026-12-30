-- Fix resolution of trusted database objects in operator/factor routines.
-- Preserve every existing owner, routine body, authorization and ACL.
-- Explicit pg_temp last prevents temporary namespaces taking precedence.
-- https://www.postgresql.org/docs/16/sql-createfunction.html
DO $$
DECLARE app_schema name:=current_schema();
        routine record;
        reviewed text[]:=ARRAY[
  'mobster_appeal_decision_payload',
  'mobster_appeal_evidence_immutable',
  'mobster_claim_candidate_snapshot',
  'mobster_claim_reference_current',
  'mobster_claim_review_metadata',
  'mobster_consumer_session_assured',
  'mobster_legacy_retirement_owner_guard',
  'mobster_legacy_review_allowed',
  'mobster_legacy_review_retired',
  'mobster_legacy_role_owner',
  'mobster_moderation_push_cancel_read',
  'mobster_moderation_push_enqueue',
  'mobster_notice_read_only_update',
  'mobster_operator_account_detail',
  'mobster_operator_account_lookup',
  'mobster_operator_account_project',
  'mobster_operator_account_revoke_sessions',
  'mobster_operator_appeal_admitted',
  'mobster_operator_appeal_detail',
  'mobster_operator_appeal_evidence',
  'mobster_operator_appeal_finish',
  'mobster_operator_appeal_page',
  'mobster_operator_appeal_prepare',
  'mobster_operator_appeal_table_owner',
  'mobster_operator_audit_immutable',
  'mobster_operator_audit_offline_only',
  'mobster_operator_candidate_detail',
  'mobster_operator_candidate_review_write',
  'mobster_operator_candidate_snapshot',
  'mobster_operator_claim_current',
  'mobster_operator_claim_decide',
  'mobster_operator_claim_detail',
  'mobster_operator_claim_evidence',
  'mobster_operator_claim_list',
  'mobster_operator_comment_hold_guard',
  'mobster_operator_content_hold_guard',
  'mobster_operator_enable_after_retirement',
  'mobster_operator_sql_context',
  'mobster_require_active_publication_creator',
  'mobster_rights_claim_candidates',
  'mobster_rights_claim_expire',
  'mobster_rights_claim_list',
  'mobster_rights_claim_owner',
  'mobster_rights_claim_project',
  'mobster_rights_claim_refs',
  'mobster_rights_claim_submit',
  'mobster_rights_claim_withdraw',
  'mobster_status_push_appeal_trigger',
  'mobster_status_push_claim_trigger',
  'mobster_status_push_claim_withdraw_trigger',
  'mobster_status_push_destination',
  'mobster_status_push_enqueue',
  'mobster_status_push_expire'
        ];
        total integer;
BEGIN
 IF app_schema IS NULL OR app_schema IN ('pg_catalog','information_schema','pg_temp') THEN
  RAISE EXCEPTION 'trusted application schema required';
 END IF;
 -- Fail migration rather than silently skipping a missing or unexpected
 -- overload. This manifest was reviewed through migration 145.
 SELECT count(*) INTO total FROM pg_catalog.pg_proc p
 JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 WHERE n.nspname=app_schema AND p.proname=ANY(reviewed) AND p.prokind='f';
 IF total<>cardinality(reviewed) OR EXISTS(
  SELECT 1 FROM unnest(reviewed) AS expected(routine_name)
  WHERE (SELECT count(*) FROM pg_catalog.pg_proc p
   JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
   WHERE n.nspname=app_schema AND p.proname=expected.routine_name AND p.prokind='f')<>1
 ) THEN
  RAISE EXCEPTION 'reviewed routine manifest mismatch';
 END IF;
 FOR routine IN SELECT p.proname,pg_catalog.oidvectortypes(p.proargtypes) AS args
  FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
  WHERE n.nspname=app_schema AND p.proname=ANY(reviewed) AND p.prokind='f'
 LOOP
  EXECUTE format('ALTER FUNCTION %I.%I(%s) SET search_path TO pg_catalog,%I,pg_temp',
     app_schema,routine.proname,routine.args,app_schema);
 END LOOP;
END $$;
