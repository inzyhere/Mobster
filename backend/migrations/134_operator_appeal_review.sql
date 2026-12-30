-- Scoped operator appeal review without impersonating the recipient or granting
-- generic RLS bypass. Definer entry points independently enforce same-transaction
-- consumed signed request, and for sensitive operations consumed exact step-up.
ALTER TABLE mobster_operator_proof_challenge ADD COLUMN consumed_xid xid8;
ALTER TABLE mobster_operator_step_up ADD COLUMN consumed_xid xid8;
ALTER TABLE mobster_operator_case_decision ADD COLUMN action_xid xid8 NOT NULL DEFAULT pg_current_xact_id();
ALTER TABLE mobster_operator_proof_challenge ADD CHECK(consumed_xid IS NULL OR consumed_at IS NOT NULL);
ALTER TABLE mobster_operator_step_up ADD CHECK(consumed_xid IS NULL OR consumed_at IS NOT NULL);

CREATE FUNCTION mobster_operator_appeal_table_owner() RETURNS boolean
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_roles r ON r.oid=c.relowner
      WHERE c.oid='mobster_moderation_appeal'::regclass AND r.rolname=current_user)
$$;
-- FORCE RLS remains for runtime. Only the actual migration-owner definer
-- functions below get the owner policy; there is no public viewer override.
CREATE POLICY mobster_appeal_operator_definer_read ON mobster_moderation_appeal FOR SELECT
 USING(mobster_operator_appeal_table_owner());
CREATE POLICY mobster_notice_operator_definer_read ON mobster_moderation_notice FOR SELECT
 USING(mobster_operator_appeal_table_owner());
CREATE POLICY mobster_appeal_operator_definer_resolve ON mobster_moderation_appeal FOR UPDATE
 USING(mobster_operator_appeal_table_owner() AND state IN ('submitted','under_review'))
 WITH CHECK(mobster_operator_appeal_table_owner() AND state IN ('upheld','overturned'));

CREATE TABLE mobster_operator_appeal_review (
 appeal_id uuid NOT NULL REFERENCES mobster_moderation_appeal(appeal_id) ON DELETE CASCADE,
 session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
 revision bigint NOT NULL CHECK(revision>0),
 statement_digest bytea NOT NULL CHECK(octet_length(statement_digest)=32),
 expires_at timestamptz NOT NULL,
 PRIMARY KEY(appeal_id,session_id,revision)
);
CREATE INDEX mobster_appeal_review_expiry_idx ON mobster_operator_appeal_review(expires_at);
CREATE TABLE mobster_moderation_appeal_resolution (
 appeal_id uuid PRIMARY KEY REFERENCES mobster_moderation_appeal(appeal_id) ON DELETE CASCADE,
 recipient_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 action text NOT NULL CHECK(action IN ('uphold','overturn')),
 reason_code text NOT NULL CHECK(reason_code IN ('policy_upheld','evidence_upheld','rights_not_confirmed',
             'mistake_confirmed','insufficient_evidence','rights_confirmed','scope_unavailable')),
 effect text NOT NULL CHECK(effect IN ('hold_unchanged','restored','released_not_restored','already_released','subject_unavailable')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE mobster_moderation_appeal_resolution ENABLE ROW LEVEL SECURITY;
ALTER TABLE mobster_moderation_appeal_resolution FORCE ROW LEVEL SECURITY;
CREATE POLICY mobster_appeal_resolution_recipient ON mobster_moderation_appeal_resolution FOR SELECT
 USING(recipient_id=nullif(current_setting('mobster.viewer',true),'')::uuid OR mobster_operator_appeal_table_owner());
CREATE POLICY mobster_appeal_resolution_definer_insert ON mobster_moderation_appeal_resolution FOR INSERT
 WITH CHECK(mobster_operator_appeal_table_owner());
REVOKE ALL ON mobster_operator_appeal_review,mobster_moderation_appeal_resolution FROM PUBLIC;
-- Strip default runtime grants from the definer-only review ledger; resolution
-- requires explicit SELECT only for the recipient inbox via RLS.
DO $$
DECLARE grantee_name name;
BEGIN
 FOR grantee_name IN
  SELECT DISTINCT r.rolname FROM pg_catalog.pg_class t
  CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
  JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
  WHERE t.oid='mobster_operator_appeal_review'::regclass AND a.grantee<>t.relowner
 LOOP
  EXECUTE format('REVOKE ALL ON TABLE mobster_operator_appeal_review FROM %I CASCADE',grantee_name);
 END LOOP;
END $$;

-- Exact wire context matches operator_proof.request_context, not decoded
-- parameters or JSON reserialization. SQL computes it from the fixed endpoint.
CREATE FUNCTION mobster_operator_sql_context(p_method text,p_target text,p_body bytea) RETURNS bytea
LANGUAGE sql IMMUTABLE SET search_path FROM CURRENT AS $$
 SELECT pg_catalog.sha256(convert_to('Mobster operator request v1','UTF8')||decode('00','hex')
   ||pg_catalog.int4send(octet_length(convert_to(p_method,'UTF8')))||convert_to(p_method,'UTF8')
   ||pg_catalog.int4send(octet_length(convert_to(p_target,'UTF8')))||convert_to(p_target,'UTF8')
   ||pg_catalog.int4send(32)||pg_catalog.sha256(p_body))
$$;

CREATE FUNCTION mobster_operator_appeal_admitted(p_session uuid,p_access bytea,p_method text,p_target text,
 p_body bytea,p_sensitive boolean) RETURNS uuid
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE v_owner uuid; v_context bytea;
BEGIN
 IF current_user=session_user OR p_access IS NULL OR octet_length(p_access)<>32
    OR p_body IS NULL OR octet_length(p_body)>65536
    OR EXISTS(SELECT 1 FROM pg_catalog.pg_class c WHERE c.oid='mobster_operator_authority'::regclass AND pg_catalog.pg_has_role(session_user,c.relowner,'MEMBER'))
    OR EXISTS(SELECT 1 FROM pg_catalog.pg_roles r WHERE
       (r.rolname=session_user OR pg_catalog.pg_has_role(session_user,r.oid,'MEMBER'))
       AND (r.rolsuper OR r.rolcreaterole OR r.rolbypassrls))
 THEN RAISE EXCEPTION 'operator admission required' USING ERRCODE='42501'; END IF;
 v_context=mobster_operator_sql_context(p_method,p_target,p_body);
 SELECT s.account_id INTO v_owner FROM mobster_operator_session s
 JOIN mobster_operator_authority a ON a.account_id=s.account_id AND a.generation=s.generation AND a.device_id=s.device_id
 JOIN mobster_auth_factor f ON f.factor_id=s.factor_id AND f.account_id=s.account_id AND f.purpose='operator' AND f.state='active'
 JOIN fluxhub_account u ON u.account_id=s.account_id AND u.account_status='active'
 WHERE s.session_id=p_session AND s.access_sha256=p_access AND s.revoked_at IS NULL
   AND s.access_expires_at>clock_timestamp() AND s.absolute_expires_at>clock_timestamp()
   AND s.last_seen_at>clock_timestamp()-interval '15 minutes' AND a.enabled AND mobster_legacy_review_retired()
   AND EXISTS(SELECT 1 FROM mobster_operator_proof_challenge c WHERE c.session_id=s.session_id AND c.kind='request'
      AND c.account_id=s.account_id AND c.generation=s.generation AND c.device_id=s.device_id
      AND c.context_sha256=v_context AND c.consumed_at IS NOT NULL AND c.consumed_xid=pg_current_xact_id())
   AND (NOT p_sensitive OR EXISTS(SELECT 1 FROM mobster_operator_step_up r
      WHERE r.session_id=s.session_id AND r.action_sha256=v_context AND r.consumed_at IS NOT NULL
        AND r.consumed_xid=pg_current_xact_id()));
 IF v_owner IS NULL THEN RAISE EXCEPTION 'operator admission required' USING ERRCODE='42501'; END IF;
 RETURN v_owner;
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_appeal_admitted(uuid,bytea,text,text,bytea,boolean) FROM PUBLIC;

CREATE FUNCTION mobster_operator_appeal_page(p_session uuid,p_access bytea,p_state text,p_limit int,p_cursor uuid)
RETURNS SETOF jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE v_owner uuid;v_target text;
BEGIN
 IF p_state NOT IN ('submitted','under_review','upheld','overturned','withdrawn') OR p_limit NOT BETWEEN 1 AND 50
 THEN RAISE EXCEPTION 'invalid appeal page'; END IF;
 v_target='/v1/admin/appeals?state='||p_state||'&limit='||p_limit::text||
    CASE WHEN p_cursor IS NULL THEN '' ELSE '&cursor='||p_cursor::text END;
 v_owner=mobster_operator_appeal_admitted(p_session,p_access,'GET',v_target,''::bytea,false);
 RETURN QUERY SELECT jsonb_build_object('appealId',a.appeal_id,'state',a.state,'revision',a.revision,
   'reason',a.reason,'createdAt',a.created_at,'policyCode',n.policy_code,'subjectKind',n.subject_kind)
 FROM mobster_moderation_appeal a JOIN mobster_moderation_notice n USING(notice_id)
 WHERE a.state=p_state AND a.recipient_id<>v_owner AND n.recipient_id=a.recipient_id
   AND (p_cursor IS NULL OR a.appeal_id>p_cursor)
 ORDER BY a.appeal_id LIMIT p_limit+1;
END;
$$;

CREATE FUNCTION mobster_operator_appeal_detail(p_session uuid,p_access bytea,p_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE v_owner uuid;v_result jsonb;
BEGIN
 v_owner=mobster_operator_appeal_admitted(p_session,p_access,'GET','/v1/admin/appeals/'||p_id::text,''::bytea,false);
 SELECT jsonb_build_object('appealId',a.appeal_id,'state',a.state,'revision',a.revision,'reason',a.reason,
      'createdAt',a.created_at,'policyCode',n.policy_code,'subjectKind',n.subject_kind,
      'caseId',d.case_id,'caseRevision',k.revision,'resolution',CASE WHEN z.appeal_id IS NULL THEN NULL ELSE
       jsonb_build_object('action',z.action,'reasonCode',z.reason_code,'effect',z.effect) END)
 INTO v_result
 FROM mobster_moderation_appeal a JOIN mobster_moderation_notice n USING(notice_id)
 JOIN mobster_operator_case_decision d USING(decision_id)
 LEFT JOIN mobster_operator_case k ON k.case_id=d.case_id
 LEFT JOIN mobster_moderation_appeal_resolution z ON z.appeal_id=a.appeal_id
 WHERE a.appeal_id=p_id AND a.recipient_id<>v_owner AND n.recipient_id=a.recipient_id;
 RETURN v_result;
END;
$$;

CREATE FUNCTION mobster_operator_appeal_evidence(p_session uuid,p_access bytea,p_id uuid,p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE v_owner uuid;v_data jsonb;v_row mobster_moderation_appeal%ROWTYPE;v_revision bigint;
BEGIN
 v_owner=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/appeals/'||p_id::text||'/evidence',p_body,true);
 v_data=convert_from(p_body,'UTF8')::jsonb;v_revision=(v_data->>'expectedRevision')::bigint;
 IF v_revision IS NULL OR v_revision<1 OR v_data<>jsonb_build_object('expectedRevision',v_revision,'purpose','review_appeal_statement') THEN
   RAISE EXCEPTION 'invalid appeal evidence purpose'; END IF;
 SELECT a.* INTO v_row FROM mobster_moderation_appeal a JOIN mobster_moderation_notice n USING(notice_id)
 WHERE a.appeal_id=p_id AND a.recipient_id<>v_owner AND n.recipient_id=a.recipient_id FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF v_row.revision<>v_revision OR v_row.state NOT IN ('submitted','under_review') THEN
    RETURN jsonb_build_object('conflict',true); END IF;
 INSERT INTO mobster_operator_appeal_review(appeal_id,session_id,revision,statement_digest,expires_at)
 VALUES(p_id,p_session,v_revision,pg_catalog.sha256(convert_to(v_row.statement,'UTF8')),clock_timestamp()+interval '5 minutes')
 ON CONFLICT(appeal_id,session_id,revision) DO UPDATE SET statement_digest=excluded.statement_digest,expires_at=excluded.expires_at;
 RETURN jsonb_build_object('appealId',p_id,'revision',v_revision,'statement',v_row.statement,'reviewValidForSeconds',300);
END;
$$;

CREATE FUNCTION mobster_appeal_decision_payload(p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE v jsonb;v_rev bigint;v_case_rev bigint;v_action text;v_reason text;
BEGIN
 v=convert_from(p_body,'UTF8')::jsonb;
 v_rev=(v->>'expectedRevision')::bigint;v_case_rev=(v->>'expectedCaseRevision')::bigint;
 v_action=v->>'action';v_reason=v->>'reasonCode';
 IF v_rev IS NULL OR v_rev<1 OR (v_case_rev IS NOT NULL AND v_case_rev<0)
   OR v_action IS NULL OR v_reason IS NULL
   OR NOT ((v_action='uphold' AND v_reason IN ('policy_upheld','evidence_upheld','rights_not_confirmed'))
        OR (v_action='overturn' AND v_reason IN ('mistake_confirmed','insufficient_evidence','rights_confirmed','scope_unavailable')))
   OR v<>jsonb_build_object('expectedRevision',v_rev,'expectedCaseRevision',v_case_rev,'action',v_action,'reasonCode',v_reason)
 THEN RAISE EXCEPTION 'invalid appeal decision'; END IF;
 RETURN v;
END;
$$;
REVOKE ALL ON FUNCTION mobster_appeal_decision_payload(bytea) FROM PUBLIC;

CREATE FUNCTION mobster_operator_appeal_prepare(p_session uuid,p_access bytea,p_id uuid,p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE v_owner uuid;v_data jsonb;v_row record;v_active boolean;
BEGIN
 v_owner=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/appeals/'||p_id::text||'/decisions',p_body,true);
 v_data=mobster_appeal_decision_payload(p_body);
 SELECT a.revision,a.state,a.statement,d.case_id,n.policy_code,k.revision AS case_revision
 INTO v_row FROM mobster_moderation_appeal a JOIN mobster_moderation_notice n USING(notice_id)
 JOIN mobster_operator_case_decision d USING(decision_id)
 LEFT JOIN mobster_operator_case k ON k.case_id=d.case_id
 WHERE a.appeal_id=p_id AND a.recipient_id<>v_owner AND n.recipient_id=a.recipient_id FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF v_row.revision<>(v_data->>'expectedRevision')::bigint OR v_row.state NOT IN ('submitted','under_review')
    OR v_row.case_revision IS DISTINCT FROM (v_data->>'expectedCaseRevision')::bigint
    OR NOT EXISTS(SELECT 1 FROM mobster_operator_appeal_review r WHERE r.appeal_id=p_id AND r.session_id=p_session
       AND r.revision=v_row.revision AND r.statement_digest=pg_catalog.sha256(convert_to(v_row.statement,'UTF8'))
       AND r.expires_at>clock_timestamp())
 THEN RETURN jsonb_build_object('conflict',true); END IF;
 SELECT EXISTS(SELECT 1 FROM mobster_operator_hold WHERE case_id=v_row.case_id AND released_at IS NULL) INTO v_active;
 RETURN jsonb_build_object('appealId',p_id,'caseId',v_row.case_id,'caseRevision',v_row.case_revision,
     'policyCode',v_row.policy_code,'activeHold',v_active);
END;
$$;

CREATE FUNCTION mobster_operator_appeal_finish(p_session uuid,p_access bytea,p_id uuid,p_body bytea,p_release uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE v_owner uuid;v_data jsonb;v_row record;v_effect text;v_expected bigint;v_new_state text;v_active boolean;
BEGIN
 v_owner=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/appeals/'||p_id::text||'/decisions',p_body,true);
 v_data=mobster_appeal_decision_payload(p_body);v_expected=(v_data->>'expectedCaseRevision')::bigint;
 SELECT a.revision,a.state,a.statement,a.recipient_id,d.case_id,k.revision AS case_revision
 INTO v_row FROM mobster_moderation_appeal a JOIN mobster_moderation_notice n USING(notice_id)
 JOIN mobster_operator_case_decision d USING(decision_id) LEFT JOIN mobster_operator_case k ON k.case_id=d.case_id
 WHERE a.appeal_id=p_id AND a.recipient_id<>v_owner AND n.recipient_id=a.recipient_id FOR UPDATE OF a;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF v_row.revision<>(v_data->>'expectedRevision')::bigint OR v_row.state NOT IN ('submitted','under_review')
    OR NOT EXISTS(SELECT 1 FROM mobster_operator_appeal_review r WHERE r.appeal_id=p_id AND r.session_id=p_session
      AND r.revision=v_row.revision AND r.statement_digest=pg_catalog.sha256(convert_to(v_row.statement,'UTF8'))
      AND r.expires_at>clock_timestamp())
 THEN RETURN jsonb_build_object('conflict',true); END IF;
 SELECT EXISTS(SELECT 1 FROM mobster_operator_hold WHERE case_id=v_row.case_id AND released_at IS NULL) INTO v_active;
 IF v_data->>'action'='uphold' THEN
   IF p_release IS NOT NULL OR v_row.case_revision IS DISTINCT FROM v_expected THEN RETURN jsonb_build_object('conflict',true); END IF;
   v_new_state='upheld';v_effect=CASE WHEN v_active THEN 'hold_unchanged' WHEN v_row.case_revision IS NULL THEN 'subject_unavailable' ELSE 'already_released' END;
 ELSE
   v_new_state='overturned';
   IF v_active THEN RETURN jsonb_build_object('conflict',true); END IF;
   IF p_release IS NULL THEN
      IF v_row.case_revision IS DISTINCT FROM v_expected THEN RETURN jsonb_build_object('conflict',true); END IF;
      v_effect=CASE WHEN v_row.case_revision IS NULL THEN 'subject_unavailable' ELSE 'already_released' END;
   ELSE
      IF v_expected IS NULL OR v_row.case_revision IS DISTINCT FROM v_expected+1 THEN RETURN jsonb_build_object('conflict',true); END IF;
      SELECT effect INTO v_effect FROM mobster_operator_case_decision WHERE decision_id=p_release
         AND case_id=v_row.case_id AND revision=v_expected+1 AND actor_id=v_owner AND session_id=p_session
         AND action='release' AND action_xid=pg_current_xact_id() AND effect IN ('restored','released_not_restored');
      IF NOT FOUND THEN RETURN jsonb_build_object('conflict',true); END IF;
   END IF;
 END IF;
 UPDATE mobster_moderation_appeal SET state=v_new_state,revision=revision+1,updated_at=clock_timestamp()
   WHERE appeal_id=p_id AND revision=v_row.revision;
 INSERT INTO mobster_moderation_appeal_resolution(appeal_id,recipient_id,action,reason_code,effect)
 VALUES(p_id,v_row.recipient_id,v_data->>'action',v_data->>'reasonCode',v_effect);
 RETURN jsonb_build_object('appealId',p_id,'state',v_new_state,'revision',v_row.revision+1,'effect',v_effect);
END;
$$;

REVOKE ALL ON FUNCTION mobster_operator_appeal_page(uuid,bytea,text,int,uuid),
 mobster_operator_appeal_detail(uuid,bytea,uuid),
 mobster_operator_appeal_evidence(uuid,bytea,uuid,bytea),
 mobster_operator_appeal_prepare(uuid,bytea,uuid,bytea),
 mobster_operator_appeal_finish(uuid,bytea,uuid,bytea,uuid) FROM PUBLIC;
-- Explicit EXECUTE grants to restricted operator runtime are a rollout step.
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD COLUMN appeal_id uuid;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision'));
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_appeal_shape CHECK (
 (event_type IN ('appeal_read','appeal_evidence','appeal_decision') AND outcome='success' AND appeal_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('appeal_read','appeal_evidence','appeal_decision') AND outcome='success') AND appeal_id IS NULL));
