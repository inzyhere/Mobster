-- Scoped human rights-claim triage. A digest is not proof. This lane never
-- changes rights, publication, content, safety or account state.
CREATE TABLE mobster_operator_claim_event (
 event_id uuid PRIMARY KEY,
 claim_id uuid NOT NULL,
 claim_revision bigint NOT NULL CHECK(claim_revision>0),
 review_revision bigint NOT NULL CHECK(review_revision>0),
 actor_id uuid NOT NULL,session_id uuid NOT NULL,
 state text NOT NULL CHECK(state IN ('needs_documentation','reviewed_no_action','refer_to_policy_review')),
 reason_code text NOT NULL CHECK(
  (state='needs_documentation' AND reason_code IN ('document_digest_only','ownership_scope_unverified','license_scope_unverified'))
  OR (state='reviewed_no_action' AND reason_code IN ('insufficient_evidence','possible_authorized_use','no_action_needed'))
  OR (state='refer_to_policy_review' AND reason_code='human_policy_review_required')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(claim_id,review_revision)
);
CREATE TRIGGER mobster_operator_claim_event_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_operator_claim_event
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();
CREATE TABLE mobster_operator_claim_evidence_review (
 claim_id uuid NOT NULL REFERENCES mobster_rights_claim(claim_id) ON DELETE CASCADE,
 session_id uuid NOT NULL REFERENCES mobster_operator_session(session_id) ON DELETE CASCADE,
 claim_revision bigint NOT NULL CHECK(claim_revision>0),
 review_revision bigint NOT NULL CHECK(review_revision>=0),
 evidence_digest bytea NOT NULL CHECK(octet_length(evidence_digest)=32),
 expires_at timestamptz NOT NULL,
 PRIMARY KEY(claim_id,session_id)
);
CREATE INDEX mobster_operator_claim_evidence_expiry_idx ON mobster_operator_claim_evidence_review(expires_at);
CREATE INDEX mobster_rights_claim_pending_idx ON mobster_rights_claim(claim_id) WHERE state='submitted';
REVOKE ALL ON mobster_operator_claim_event,mobster_operator_claim_evidence_review FROM PUBLIC;
DO $$
DECLARE x record;
BEGIN
 FOR x IN SELECT t.oid::regclass AS tab,r.rolname FROM pg_catalog.pg_class t
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee WHERE t.oid IN ('mobster_operator_claim_event'::regclass,'mobster_operator_claim_evidence_review'::regclass)
 AND a.grantee<>t.relowner
 LOOP EXECUTE format('REVOKE ALL ON TABLE %s FROM %I CASCADE',x.tab,x.rolname); END LOOP;
END $$;

CREATE OR REPLACE FUNCTION mobster_rights_claim_expire() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE removed int;
BEGIN
 WITH expired AS (SELECT claim_id,session_id FROM mobster_operator_claim_evidence_review WHERE expires_at<=clock_timestamp()
  ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED)
 DELETE FROM mobster_operator_claim_evidence_review e USING expired x WHERE e.claim_id=x.claim_id AND e.session_id=x.session_id;
 WITH old AS (SELECT claim_id FROM mobster_rights_claim WHERE expires_at<=clock_timestamp()
  ORDER BY expires_at,claim_id LIMIT 100 FOR UPDATE SKIP LOCKED)
 DELETE FROM mobster_rights_claim c USING old WHERE c.claim_id=old.claim_id;
 GET DIAGNOSTICS removed=ROW_COUNT;
 RETURN removed;
END;
$$;

-- Only a current public candidate and reference, never private or self
-- claimant/subject. Metadata list uses bounded projections; exact read/action
-- rechecks immutable versions, reference eligibility and privacy under locks.
CREATE FUNCTION mobster_operator_claim_current(p_owner uuid,p_claim uuid) RETURNS mobster_rights_claim
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE c mobster_rights_claim%ROWTYPE;v jsonb;
BEGIN
 SELECT * INTO c FROM mobster_rights_claim WHERE claim_id=p_claim AND claimant_id<>p_owner
  AND state='submitted' AND expires_at>clock_timestamp();
 IF NOT FOUND THEN RETURN NULL; END IF;
 -- Do not lock claim before reference/accounts; the claimant and withdrawal
 -- routes acquire these in the same order.
 v=mobster_claim_candidate_snapshot(c.claimant_id,c.reference_id,c.candidate_id);
 IF v IS NULL OR (v->>'referenceRevision')::bigint<>c.reference_revision OR v->>'sourceVersion'<>c.source_version
  OR v->>'candidateVersion'<>c.candidate_version OR v->>'rightsBasis'<>c.rights_basis OR v->>'territory'<>c.territory
  OR EXISTS(SELECT 1 FROM content_item ci WHERE ci.content_id=c.candidate_id AND ci.creator_account_id=p_owner)
 THEN RETURN NULL; END IF;
 SELECT * INTO c FROM mobster_rights_claim WHERE claim_id=p_claim AND claimant_id<>p_owner
  AND state='submitted' AND expires_at>clock_timestamp() FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 RETURN c;
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_claim_current(uuid,uuid) FROM PUBLIC;

CREATE FUNCTION mobster_claim_review_metadata(c mobster_rights_claim) RETURNS jsonb
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT jsonb_build_object('claimId',(c).claim_id,'referenceId',(c).reference_id,'candidateId',(c).candidate_id,
  'claimRevision',(c).revision,'referenceRevision',(c).reference_revision,'territory',(c).territory,
  'rightsBasis',(c).rights_basis,'createdAt',(c).created_at,'expiresAt',(c).expires_at,
  'reviewRevision',coalesce(e.review_revision,0),'reviewState',coalesce(e.state,'pending'),'reviewReason',e.reason_code,'status','claim_only')
 FROM (SELECT 1) a LEFT JOIN LATERAL (
  SELECT review_revision,state,reason_code FROM mobster_operator_claim_event WHERE claim_id=(c).claim_id
   AND claim_revision=(c).revision ORDER BY review_revision DESC LIMIT 1
 ) e ON true
$$;
REVOKE ALL ON FUNCTION mobster_claim_review_metadata(mobster_rights_claim) FROM PUBLIC;

CREATE OR REPLACE FUNCTION mobster_rights_claim_project(c mobster_rights_claim) RETURNS jsonb
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT jsonb_build_object('claimId',(c).claim_id,'referenceId',(c).reference_id,'candidateId',(c).candidate_id,
  'referenceRevision',(c).reference_revision,'state',(c).state,'revision',(c).revision,'territory',(c).territory,
  'rightsBasis',(c).rights_basis,'createdAt',(c).created_at,'expiresAt',(c).expires_at,'status','claim_only',
  'reviewState',CASE WHEN (c).state='withdrawn' THEN 'withdrawn' ELSE coalesce(e.state,'pending') END,
  'reviewReason',CASE WHEN (c).state='withdrawn' THEN NULL ELSE e.reason_code END)
 FROM (SELECT 1) a LEFT JOIN LATERAL (
  SELECT state,reason_code FROM mobster_operator_claim_event WHERE claim_id=(c).claim_id AND claim_revision=(c).revision
  ORDER BY review_revision DESC LIMIT 1
 ) e ON true
$$;

CREATE FUNCTION mobster_operator_claim_list(p_session uuid,p_access bytea,p_after uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;target text;answer jsonb;
BEGIN
 target='/v1/admin/rights-claims'||CASE WHEN p_after IS NULL THEN '' ELSE '?after='||p_after::text END;
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'GET',target,''::bytea,false);
 WITH candidate AS MATERIALIZED (
  SELECT c.claim_id,mobster_claim_review_metadata(c) AS item FROM mobster_rights_claim c
  JOIN mobster_rights_reference r ON r.reference_id=c.reference_id AND r.revision=c.reference_revision AND r.state='approved'
  JOIN content_item src ON src.content_id=r.content_id AND src.creator_account_id=c.claimant_id
  JOIN content_item dst ON dst.content_id=c.candidate_id AND dst.creator_account_id<>owner_id
  JOIN fluxhub_account sa ON sa.account_id=c.claimant_id AND sa.account_status='active'
  JOIN fluxhub_account da ON da.account_id=dst.creator_account_id AND da.account_status='active'
  WHERE c.claimant_id<>owner_id AND c.state='submitted' AND c.expires_at>clock_timestamp()
   AND r.valid_from<=(clock_timestamp() AT TIME ZONE 'UTC')::date AND r.valid_until>(clock_timestamp() AT TIME ZONE 'UTC')::date
   AND src.visibility='public' AND dst.visibility='public' AND src.deleted_at IS NULL AND dst.deleted_at IS NULL
   AND src.publication_state='published' AND dst.publication_state='published'
   AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id IN(c.claimant_id,dst.creator_account_id) AND p.account_mode='private')
   AND NOT EXISTS(SELECT 1 FROM mobster_private_media_transition t WHERE t.account_id IN(c.claimant_id,dst.creator_account_id))
   AND (p_after IS NULL OR c.claim_id>p_after)
  ORDER BY c.claim_id LIMIT 26
 ), first_page AS (SELECT * FROM candidate ORDER BY claim_id LIMIT 25)
 SELECT jsonb_build_object('items',coalesce((SELECT jsonb_agg(item ORDER BY claim_id) FROM first_page),'[]'::jsonb),
  'nextCursor',CASE WHEN (SELECT count(*) FROM candidate)>25 THEN (SELECT claim_id FROM first_page ORDER BY claim_id DESC LIMIT 1) END) INTO answer;
 RETURN answer;
END;
$$;

CREATE FUNCTION mobster_operator_claim_detail(p_session uuid,p_access bytea,p_claim uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;c mobster_rights_claim%ROWTYPE;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'GET','/v1/admin/rights-claims/'||p_claim::text,''::bytea,false);
 c=mobster_operator_claim_current(owner_id,p_claim);
 IF c.claim_id IS NULL THEN RETURN NULL; END IF;
 RETURN mobster_claim_review_metadata(c);
END;
$$;

CREATE FUNCTION mobster_operator_claim_evidence(p_session uuid,p_access bytea,p_claim uuid,p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;c mobster_rights_claim%ROWTYPE;v jsonb;b jsonb;claim_rev bigint;review_rev bigint;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/rights-claims/'||p_claim::text||'/evidence',p_body,true);
 b=convert_from(p_body,'UTF8')::jsonb;claim_rev=(b->>'expectedClaimRevision')::bigint;review_rev=(b->>'expectedReviewRevision')::bigint;
 IF claim_rev IS NULL OR claim_rev<1 OR review_rev IS NULL OR review_rev<0
  OR b<>jsonb_build_object('expectedClaimRevision',claim_rev,'expectedReviewRevision',review_rev,'purpose','review_claim_statement')
 THEN RAISE EXCEPTION 'invalid claim evidence request'; END IF;
 c=mobster_operator_claim_current(owner_id,p_claim);
 IF c.claim_id IS NULL THEN RETURN NULL; END IF;
 v=mobster_claim_review_metadata(c);
 IF c.revision<>claim_rev OR (v->>'reviewRevision')::bigint<>review_rev THEN RETURN jsonb_build_object('conflict',true); END IF;
 INSERT INTO mobster_operator_claim_evidence_review(claim_id,session_id,claim_revision,review_revision,evidence_digest,expires_at)
 VALUES(p_claim,p_session,claim_rev,review_rev,pg_catalog.sha256(convert_to(c.statement,'UTF8')||c.evidence_sha256),clock_timestamp()+interval '5 minutes')
 ON CONFLICT(claim_id,session_id) DO UPDATE SET claim_revision=excluded.claim_revision,review_revision=excluded.review_revision,
  evidence_digest=excluded.evidence_digest,expires_at=excluded.expires_at;
 RETURN v||jsonb_build_object('statement',c.statement,'documentDigest',encode(c.evidence_sha256,'hex'),'attested',c.attested,'reviewValidForSeconds',300);
END;
$$;

CREATE FUNCTION mobster_operator_claim_decide(p_session uuid,p_access bytea,p_claim uuid,p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;c mobster_rights_claim%ROWTYPE;v jsonb;b jsonb;claim_rev bigint;review_rev bigint;chosen text;reason text;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/rights-claims/'||p_claim::text||'/actions',p_body,true);
 b=convert_from(p_body,'UTF8')::jsonb;claim_rev=(b->>'expectedClaimRevision')::bigint;review_rev=(b->>'expectedReviewRevision')::bigint;
 chosen=b->>'action';reason=b->>'reasonCode';
 IF claim_rev IS NULL OR claim_rev<1 OR review_rev IS NULL OR review_rev<0 OR review_rev>=9223372036854775807 OR chosen IS NULL OR reason IS NULL
  OR NOT ((chosen='needs_documentation' AND reason IN ('document_digest_only','ownership_scope_unverified','license_scope_unverified'))
  OR (chosen='reviewed_no_action' AND reason IN ('insufficient_evidence','possible_authorized_use','no_action_needed'))
  OR (chosen='refer_to_policy_review' AND reason='human_policy_review_required'))
  OR b<>jsonb_build_object('expectedClaimRevision',claim_rev,'expectedReviewRevision',review_rev,'action',chosen,'reasonCode',reason)
 THEN RAISE EXCEPTION 'invalid claim review decision'; END IF;
 c=mobster_operator_claim_current(owner_id,p_claim);
 IF c.claim_id IS NULL THEN RETURN NULL; END IF;
 v=mobster_claim_review_metadata(c);
 IF c.revision<>claim_rev OR (v->>'reviewRevision')::bigint<>review_rev
  OR NOT EXISTS(SELECT 1 FROM mobster_operator_claim_evidence_review e WHERE e.claim_id=p_claim AND e.session_id=p_session
   AND e.claim_revision=claim_rev AND e.review_revision=review_rev
   AND e.evidence_digest=pg_catalog.sha256(convert_to(c.statement,'UTF8')||c.evidence_sha256) AND e.expires_at>clock_timestamp())
 THEN RETURN jsonb_build_object('conflict',true); END IF;
 INSERT INTO mobster_operator_claim_event(event_id,claim_id,claim_revision,review_revision,actor_id,session_id,state,reason_code)
 VALUES(gen_random_uuid(),p_claim,claim_rev,review_rev+1,owner_id,p_session,chosen,reason);
 DELETE FROM mobster_operator_claim_evidence_review WHERE claim_id=p_claim AND session_id=p_session;
 RETURN v||jsonb_build_object('reviewRevision',review_rev+1,'reviewState',chosen,'reviewReason',reason);
END;
$$;

REVOKE ALL ON FUNCTION mobster_operator_claim_list(uuid,bytea,uuid),mobster_operator_claim_detail(uuid,bytea,uuid),
 mobster_operator_claim_evidence(uuid,bytea,uuid,bytea),mobster_operator_claim_decide(uuid,bytea,uuid,bytea) FROM PUBLIC;

ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches','reference_candidate_read','reference_candidate_review',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision','operations_read',
 'case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed',
 'account_lookup','account_read','account_sessions_revoke','rights_claim_list','rights_claim_read','rights_claim_evidence','rights_claim_decision'));
ALTER TABLE mobster_operator_audit ADD COLUMN rights_claim_id uuid;
ALTER TABLE mobster_operator_audit ADD CHECK (
 (event_type IN ('rights_claim_read','rights_claim_evidence','rights_claim_decision') AND outcome='success'
   AND rights_claim_id IS NOT NULL AND session_id IS NOT NULL AND actor_id IS NOT NULL)
 OR (NOT(event_type IN ('rights_claim_read','rights_claim_evidence','rights_claim_decision') AND outcome='success') AND rights_claim_id IS NULL));

DO $$
DECLARE f record;
BEGIN
 FOR f IN SELECT p.oid::regprocedure AS signature,r.rolname FROM pg_catalog.pg_proc p
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
 WHERE p.pronamespace=(SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=current_schema())
 AND p.proname IN ('mobster_operator_claim_current','mobster_claim_review_metadata','mobster_operator_claim_list',
 'mobster_operator_claim_detail','mobster_operator_claim_evidence','mobster_operator_claim_decide')
 AND a.grantee<>p.proowner
 LOOP EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I CASCADE',f.signature,f.rolname); END LOOP;
END $$;
