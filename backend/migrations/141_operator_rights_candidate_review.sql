-- Exact-hash candidates can be triaged, never deemed infringement or hidden
-- solely because of a fingerprint. A fresh independent claim/report remains
-- necessary for a separate scoped moderation decision.
CREATE TABLE mobster_operator_candidate_review (
 event_id uuid PRIMARY KEY,
 reference_id uuid NOT NULL,
 candidate_id uuid NOT NULL,
 reference_revision bigint NOT NULL CHECK(reference_revision>0),
 revision bigint NOT NULL CHECK(revision>0),
 candidate_version text NOT NULL CHECK(length(candidate_version) BETWEEN 1 AND 512),
 state text NOT NULL CHECK(state IN ('needs_rights_evidence','reviewed_no_action')),
 reason_code text NOT NULL CHECK(
   (state='needs_rights_evidence' AND reason_code IN ('license_scope_unknown','ownership_conflict','documentary_evidence_needed'))
   OR (state='reviewed_no_action' AND reason_code IN ('authorized_use','insufficient_evidence','no_action_needed'))),
 actor_id uuid NOT NULL,session_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(reference_id,candidate_id,revision)
);
REVOKE ALL ON mobster_operator_candidate_review FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
 FOR grantee_name IN
   SELECT DISTINCT r.rolname FROM pg_catalog.pg_class t
   CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
   JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
   WHERE t.oid='mobster_operator_candidate_review'::regclass AND a.grantee<>t.relowner
 LOOP
   EXECUTE format('REVOKE ALL ON TABLE mobster_operator_candidate_review FROM %I CASCADE',grantee_name);
 END LOOP;
END $$;
CREATE TRIGGER mobster_operator_candidate_review_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_operator_candidate_review
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();

-- Invoked only by the two proof-bound definer functions below. Lock the
-- reference, both affected account rows in UUID order, source and candidate
-- snapshots; privacy transitions use the same account lock.
CREATE FUNCTION mobster_operator_candidate_snapshot(p_owner uuid,p_reference uuid,p_candidate uuid) RETURNS jsonb
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE r mobster_rights_reference%ROWTYPE;source_owner uuid;candidate_owner uuid;
 locked_count int;candidate_version text;latest mobster_operator_candidate_review%ROWTYPE;
BEGIN
 SELECT * INTO r FROM mobster_rights_reference WHERE reference_id=p_reference FOR UPDATE;
 IF NOT FOUND OR r.state<>'approved' OR r.valid_from>(clock_timestamp() AT TIME ZONE 'UTC')::date
    OR r.valid_until<=(clock_timestamp() AT TIME ZONE 'UTC')::date OR r.content_id=p_candidate THEN RETURN NULL; END IF;
 SELECT creator_account_id INTO source_owner FROM content_item WHERE content_id=r.content_id;
 SELECT creator_account_id INTO candidate_owner FROM content_item WHERE content_id=p_candidate;
 IF source_owner IS NULL OR candidate_owner IS NULL OR source_owner=candidate_owner
    OR source_owner=p_owner OR candidate_owner=p_owner THEN RETURN NULL; END IF;
 PERFORM account_id FROM fluxhub_account WHERE account_id IN (source_owner,candidate_owner)
   AND account_status='active' ORDER BY account_id FOR SHARE;
 GET DIAGNOSTICS locked_count=ROW_COUNT;
 IF locked_count<>2 THEN RETURN NULL; END IF;
 PERFORM 1 FROM content_item ci
 JOIN fluxhub_upload_session u ON u.content_id=ci.content_id AND u.creator_account_id=ci.creator_account_id
 JOIN content_asset_rights_declaration d ON d.content_id=ci.content_id AND d.creator_account_id=ci.creator_account_id
 WHERE ci.content_id=r.content_id AND ci.creator_account_id=source_owner AND d.declaration_id=r.declaration_id
   AND ci.source_type='catalogue_asset' AND ci.media_type=r.media_type AND ci.visibility='public'
   AND ci.publication_state='published' AND ci.moderation_state='approved' AND ci.rights_state='cleared'
   AND ci.safety_state='clean' AND ci.availability_state='available' AND ci.deleted_at IS NULL AND ci.post_job IS NULL
   AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=source_owner AND p.account_mode='private')
   AND NOT EXISTS(SELECT 1 FROM mobster_private_media_transition t WHERE t.account_id=source_owner)
   AND u.state='verified' AND u.verified_sha256=r.source_sha256 AND u.object_version=r.source_version
   AND u.object_version LIKE 'sha256:'||u.verified_sha256||':%'
   AND d.review_state='accepted' AND d.attested AND d.rights_basis IN ('owns','authorized','licensed','permission')
   AND d.reviewer_account_id IS NOT NULL AND d.reviewer_account_id<>d.creator_account_id
   AND NOT EXISTS(SELECT 1 FROM content_asset_rights_declaration d2 WHERE d2.content_id=d.content_id AND d2.declaration_version>d.declaration_version)
   AND (SELECT s.verdict FROM content_safety_assessment s WHERE s.content_id=ci.content_id AND s.sha256=u.verified_sha256
     ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1)='clean' FOR UPDATE OF ci,u,d;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT u.object_version INTO candidate_version FROM content_item ci
 JOIN fluxhub_upload_session u ON u.content_id=ci.content_id AND u.creator_account_id=ci.creator_account_id
 WHERE ci.content_id=p_candidate AND ci.creator_account_id=candidate_owner AND ci.source_type='catalogue_asset'
   AND ci.media_type=r.media_type AND ci.visibility='public' AND ci.publication_state='published'
   AND ci.moderation_state='approved' AND ci.rights_state='cleared' AND ci.safety_state='clean'
   AND ci.availability_state='available' AND ci.deleted_at IS NULL AND ci.post_job IS NULL
   AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=candidate_owner AND p.account_mode='private')
   AND NOT EXISTS(SELECT 1 FROM mobster_private_media_transition t WHERE t.account_id=candidate_owner)
   AND u.state='verified' AND u.verified_sha256=r.source_sha256 AND u.object_version LIKE 'sha256:'||u.verified_sha256||':%'
   AND (SELECT s.verdict FROM content_safety_assessment s WHERE s.content_id=ci.content_id AND s.sha256=u.verified_sha256
     ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1)='clean' FOR UPDATE OF ci,u;
 IF NOT FOUND OR length(candidate_version)>512 THEN RETURN NULL; END IF;
 SELECT * INTO latest FROM mobster_operator_candidate_review WHERE reference_id=p_reference AND candidate_id=p_candidate
   ORDER BY revision DESC LIMIT 1;
 RETURN jsonb_build_object('referenceId',p_reference,'contentId',p_candidate,'referenceRevision',r.revision,
   'revision',COALESCE(latest.revision,0),'state',CASE WHEN latest.revision IS NULL THEN 'pending'
   WHEN latest.reference_revision<>r.revision OR latest.candidate_version<>candidate_version THEN 'stale' ELSE latest.state END,
   'reasonCode',CASE WHEN latest.reference_revision=r.revision AND latest.candidate_version=candidate_version THEN latest.reason_code ELSE NULL END,
   'candidateVersion',candidate_version,'status','candidate_only');
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_candidate_snapshot(uuid,uuid,uuid) FROM PUBLIC;

CREATE FUNCTION mobster_operator_candidate_detail(p_session uuid,p_access bytea,p_reference uuid,p_candidate uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;v jsonb;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'GET','/v1/admin/references/'||p_reference::text||'/matches/'||p_candidate::text,''::bytea,false);
 v=mobster_operator_candidate_snapshot(owner_id,p_reference,p_candidate);
 RETURN v-'candidateVersion';
END;
$$;

CREATE FUNCTION mobster_operator_candidate_review_write(p_session uuid,p_access bytea,p_reference uuid,p_candidate uuid,p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;v jsonb;b jsonb;expected bigint;ref_expected bigint;chosen text;reason text;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/references/'||p_reference::text||'/matches/'||p_candidate::text||'/review',p_body,true);
 b=convert_from(p_body,'UTF8')::jsonb;expected=(b->>'expectedRevision')::bigint;
 ref_expected=(b->>'expectedReferenceRevision')::bigint;chosen=b->>'action';reason=b->>'reasonCode';
 IF expected IS NULL OR expected<0 OR expected>=9223372036854775807 OR ref_expected IS NULL OR ref_expected<1
   OR chosen IS NULL OR reason IS NULL
   OR NOT ((chosen='needs_rights_evidence' AND reason IN ('license_scope_unknown','ownership_conflict','documentary_evidence_needed'))
      OR (chosen='reviewed_no_action' AND reason IN ('authorized_use','insufficient_evidence','no_action_needed')))
   OR b<>jsonb_build_object('expectedRevision',expected,'expectedReferenceRevision',ref_expected,'action',chosen,'reasonCode',reason)
 THEN RAISE EXCEPTION 'invalid candidate review'; END IF;
 v=mobster_operator_candidate_snapshot(owner_id,p_reference,p_candidate);
 IF v IS NULL THEN RETURN NULL; END IF;
 IF expected<>(v->>'revision')::bigint OR ref_expected<>(v->>'referenceRevision')::bigint
   THEN RETURN jsonb_build_object('conflict',true); END IF;
 INSERT INTO mobster_operator_candidate_review(event_id,reference_id,candidate_id,reference_revision,revision,candidate_version,state,reason_code,actor_id,session_id)
 VALUES(gen_random_uuid(),p_reference,p_candidate,ref_expected,expected+1,v->>'candidateVersion',chosen,reason,owner_id,p_session);
 RETURN (v-'candidateVersion')||jsonb_build_object('revision',expected+1,'state',chosen,'reasonCode',reason);
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_candidate_detail(uuid,bytea,uuid,uuid),
 mobster_operator_candidate_review_write(uuid,bytea,uuid,uuid,bytea) FROM PUBLIC;

ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches','reference_candidate_read','reference_candidate_review',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision','operations_read',
 'case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed',
 'account_lookup','account_read','account_sessions_revoke'));
ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_reference_shape;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_reference_shape CHECK (
 (event_type IN ('reference_read','reference_register','reference_action','reference_matches','reference_candidate_read','reference_candidate_review')
  AND outcome='success' AND reference_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('reference_read','reference_register','reference_action','reference_matches','reference_candidate_read','reference_candidate_review') AND outcome='success') AND reference_id IS NULL));
ALTER TABLE mobster_operator_audit ADD COLUMN candidate_target_id uuid;
ALTER TABLE mobster_operator_audit ADD CHECK (
 (event_type IN ('reference_candidate_read','reference_candidate_review') AND outcome='success' AND candidate_target_id IS NOT NULL AND session_id IS NOT NULL)
 OR (NOT(event_type IN ('reference_candidate_read','reference_candidate_review') AND outcome='success') AND candidate_target_id IS NULL));
