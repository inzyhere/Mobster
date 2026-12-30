-- Authenticated first-party claimant evidence intake. This does not open a
-- moderation report, request a takedown, establish ownership, or change content.
CREATE TABLE mobster_rights_claim (
 claim_id uuid PRIMARY KEY,
 claimant_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 reference_id uuid NOT NULL,
 candidate_id uuid NOT NULL,
 reference_revision bigint NOT NULL CHECK(reference_revision>0),
 source_version text NOT NULL CHECK(length(source_version) BETWEEN 1 AND 512),
 candidate_version text NOT NULL CHECK(length(candidate_version) BETWEEN 1 AND 512),
 rights_basis text NOT NULL CHECK(rights_basis IN ('owns','authorized','licensed','permission')),
 territory text NOT NULL CHECK(territory='WORLD' OR territory ~ '^[A-Z]{2}$'),
 statement text NOT NULL CHECK(length(btrim(statement)) BETWEEN 1 AND 1000),
 evidence_sha256 bytea NOT NULL CHECK(octet_length(evidence_sha256)=32),
 attested boolean NOT NULL CHECK(attested),
 state text NOT NULL DEFAULT 'submitted' CHECK(state IN ('submitted','withdrawn')),
 revision bigint NOT NULL DEFAULT 1 CHECK(revision>0),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT(clock_timestamp()+interval '90 days'),
 withdrawn_at timestamptz,
 UNIQUE(claimant_id,reference_id,candidate_id),
 CHECK((state='withdrawn')=(withdrawn_at IS NOT NULL))
);
CREATE INDEX mobster_rights_claim_owner_idx ON mobster_rights_claim(claimant_id,claim_id);
CREATE INDEX mobster_rights_claim_recent_idx ON mobster_rights_claim(claimant_id,created_at DESC);
CREATE INDEX mobster_rights_claim_expiry_idx ON mobster_rights_claim(expires_at,claim_id);
REVOKE ALL ON mobster_rights_claim FROM PUBLIC;
DO $$
DECLARE n name;
BEGIN
 FOR n IN SELECT DISTINCT r.rolname FROM pg_catalog.pg_class t
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
 WHERE t.oid='mobster_rights_claim'::regclass AND a.grantee<>t.relowner
 LOOP EXECUTE format('REVOKE ALL ON TABLE mobster_rights_claim FROM %I CASCADE',n); END LOOP;
END $$;

-- Privileged SQL endpoints revalidate the exact native bearer digest, even
-- when an application already checked it. No claimant identity from payload.
CREATE FUNCTION mobster_rights_claim_owner(p_access bytea,p_lock boolean DEFAULT false) RETURNS uuid
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;
BEGIN
 IF p_access IS NULL OR octet_length(p_access)<>32 THEN RETURN NULL; END IF;
 IF p_lock THEN
  SELECT s.account_id INTO owner_id FROM fluxhub_auth_session s JOIN fluxhub_account a ON a.account_id=s.account_id
   WHERE s.access_token_sha256=p_access AND s.revoked_at IS NULL AND s.access_expires_at>clock_timestamp()
   AND a.account_status='active' AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id) FOR SHARE OF s;
 ELSE
  SELECT s.account_id INTO owner_id FROM fluxhub_auth_session s JOIN fluxhub_account a ON a.account_id=s.account_id
   WHERE s.access_token_sha256=p_access AND s.revoked_at IS NULL AND s.access_expires_at>clock_timestamp()
   AND a.account_status='active' AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id);
 END IF;
 RETURN owner_id;
END;
$$;
REVOKE ALL ON FUNCTION mobster_rights_claim_owner(bytea,boolean) FROM PUBLIC;
CREATE FUNCTION mobster_claim_candidate_snapshot(p_claimant uuid,p_reference uuid,p_candidate uuid) RETURNS jsonb
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE r mobster_rights_reference%ROWTYPE;source_owner uuid;candidate_owner uuid;
 locked_count int;candidate_version text;source_basis text;
BEGIN
 SELECT * INTO r FROM mobster_rights_reference WHERE reference_id=p_reference FOR UPDATE;
 IF NOT FOUND OR r.state<>'approved' OR r.valid_from>(clock_timestamp() AT TIME ZONE 'UTC')::date
    OR r.valid_until<=(clock_timestamp() AT TIME ZONE 'UTC')::date OR r.content_id=p_candidate THEN RETURN NULL; END IF;
 SELECT creator_account_id INTO source_owner FROM content_item WHERE content_id=r.content_id;
 SELECT creator_account_id INTO candidate_owner FROM content_item WHERE content_id=p_candidate;
 IF source_owner IS NULL OR candidate_owner IS NULL OR source_owner=candidate_owner
    OR source_owner<>p_claimant OR candidate_owner=p_claimant THEN RETURN NULL; END IF;
 PERFORM account_id FROM fluxhub_account WHERE account_id IN (source_owner,candidate_owner)
   AND account_status='active' ORDER BY account_id FOR UPDATE;
 GET DIAGNOSTICS locked_count=ROW_COUNT;
 IF locked_count<>2 OR EXISTS(SELECT 1 FROM account_block b
  WHERE (b.blocker_account_id=source_owner AND b.blocked_account_id=candidate_owner)
     OR (b.blocker_account_id=candidate_owner AND b.blocked_account_id=source_owner)) THEN RETURN NULL; END IF;
 SELECT d.rights_basis INTO source_basis FROM content_item ci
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
 RETURN jsonb_build_object('referenceId',p_reference,'contentId',p_candidate,'referenceRevision',r.revision,
  'sourceId',r.content_id,'sourceVersion',r.source_version,'sourceSha256',r.source_sha256,
  'candidateVersion',candidate_version,'rightsBasis',source_basis,'territory',r.territory);
END;
$$;
REVOKE ALL ON FUNCTION mobster_claim_candidate_snapshot(uuid,uuid,uuid) FROM PUBLIC;

-- Coarse recipient projection: no statement, digest, version or other user identity returned.
CREATE FUNCTION mobster_rights_claim_project(c mobster_rights_claim) RETURNS jsonb
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT jsonb_build_object('claimId',(c).claim_id,'referenceId',(c).reference_id,'candidateId',(c).candidate_id,
  'referenceRevision',(c).reference_revision,'state',(c).state,'revision',(c).revision,'territory',(c).territory,
  'rightsBasis',(c).rights_basis,'createdAt',(c).created_at,'expiresAt',(c).expires_at,'status','claim_only')
$$;
REVOKE ALL ON FUNCTION mobster_rights_claim_project(mobster_rights_claim) FROM PUBLIC;

CREATE FUNCTION mobster_claim_reference_current(p_owner uuid,p_reference uuid,p_after uuid) RETURNS TABLE(reference_id uuid,content_id uuid,revision bigint,territory text,valid_until date,rights_basis text,source_sha256 char(64),media_type text)
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT r.reference_id,r.content_id,r.revision,r.territory,r.valid_until,d.rights_basis,r.source_sha256,r.media_type
 FROM mobster_rights_reference r JOIN content_item ci ON ci.content_id=r.content_id
 JOIN fluxhub_account a ON a.account_id=ci.creator_account_id AND a.account_status='active'
 JOIN fluxhub_upload_session u ON u.content_id=ci.content_id AND u.creator_account_id=ci.creator_account_id
 JOIN content_asset_rights_declaration d ON d.declaration_id=r.declaration_id AND d.content_id=ci.content_id AND d.creator_account_id=p_owner
 WHERE ci.creator_account_id=p_owner AND r.state='approved'
  AND (p_reference IS NULL OR r.reference_id=p_reference) AND (p_after IS NULL OR r.reference_id>p_after) AND r.valid_from<=(statement_timestamp() AT TIME ZONE 'UTC')::date
  AND r.valid_until>(statement_timestamp() AT TIME ZONE 'UTC')::date
  AND ci.source_type='catalogue_asset' AND ci.media_type=r.media_type AND ci.visibility='public'
  AND ci.publication_state='published' AND ci.moderation_state='approved' AND ci.rights_state='cleared'
  AND ci.safety_state='clean' AND ci.availability_state='available' AND ci.deleted_at IS NULL AND ci.post_job IS NULL
  AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=p_owner AND p.account_mode='private')
  AND NOT EXISTS(SELECT 1 FROM mobster_private_media_transition t WHERE t.account_id=p_owner)
  AND u.state='verified' AND u.verified_sha256=r.source_sha256 AND u.object_version=r.source_version
  AND u.object_version LIKE 'sha256:'||u.verified_sha256||':%'
  AND d.review_state='accepted' AND d.attested AND d.rights_basis IN ('owns','authorized','licensed','permission')
  AND d.reviewer_account_id IS NOT NULL AND d.reviewer_account_id<>d.creator_account_id
  AND NOT EXISTS(SELECT 1 FROM content_asset_rights_declaration d2 WHERE d2.content_id=d.content_id AND d2.declaration_version>d.declaration_version)
  AND (SELECT s.verdict FROM content_safety_assessment s WHERE s.content_id=ci.content_id AND s.sha256=u.verified_sha256
    ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1)='clean'
 ORDER BY r.reference_id LIMIT 26
$$;
REVOKE ALL ON FUNCTION mobster_claim_reference_current(uuid,uuid,uuid) FROM PUBLIC;

CREATE FUNCTION mobster_rights_claim_refs(p_access bytea,p_after uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;answer jsonb;
BEGIN
 owner_id=mobster_rights_claim_owner(p_access);
 IF owner_id IS NULL THEN RETURN NULL; END IF;
 WITH result AS MATERIALIZED (
  SELECT r.reference_id, jsonb_build_object('referenceId',r.reference_id,'contentId',r.content_id,
   'revision',r.revision,'territory',r.territory,'validUntil',r.valid_until,'rightsBasis',r.rights_basis) AS item
  FROM mobster_claim_reference_current(owner_id,NULL,p_after) r
  ORDER BY r.reference_id LIMIT 26
 ), first_page AS (SELECT * FROM result ORDER BY reference_id LIMIT 25)
 SELECT jsonb_build_object('items',coalesce((SELECT jsonb_agg(item ORDER BY reference_id) FROM first_page),'[]'::jsonb),
  'nextCursor',CASE WHEN (SELECT count(*) FROM result)>25 THEN (SELECT reference_id FROM first_page ORDER BY reference_id DESC LIMIT 1) END) INTO answer;
 RETURN answer;
END;
$$;

CREATE FUNCTION mobster_rights_claim_candidates(p_access bytea,p_reference uuid,p_after uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;ref record;answer jsonb;
BEGIN
 owner_id=mobster_rights_claim_owner(p_access);
 IF owner_id IS NULL THEN RETURN NULL; END IF;
 SELECT * INTO ref FROM mobster_claim_reference_current(owner_id,p_reference,NULL) r;
 IF NOT FOUND THEN RETURN NULL; END IF;
 WITH result AS MATERIALIZED (
  SELECT ci.content_id,jsonb_build_object('contentId',ci.content_id,'mediaType',ci.media_type,
   'title',left(coalesce(ci.title,''),160),'createdAt',ci.created_at,'status','candidate_only') AS item
  FROM fluxhub_upload_session u JOIN content_item ci ON ci.content_id=u.content_id AND ci.creator_account_id=u.creator_account_id
  JOIN fluxhub_account a ON a.account_id=ci.creator_account_id AND a.account_status='active'
  WHERE u.state='verified' AND u.verified_sha256=ref.source_sha256 AND u.object_version LIKE 'sha256:'||u.verified_sha256||':%'
   AND ci.creator_account_id<>owner_id AND ci.content_id<>ref.content_id AND ci.source_type='catalogue_asset'
   AND ci.media_type=ref.media_type AND ci.visibility='public' AND ci.publication_state='published'
   AND ci.moderation_state='approved' AND ci.rights_state='cleared' AND ci.safety_state='clean'
   AND ci.availability_state='available' AND ci.deleted_at IS NULL AND ci.post_job IS NULL
   AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=ci.creator_account_id AND p.account_mode='private')
   AND NOT EXISTS(SELECT 1 FROM mobster_private_media_transition t WHERE t.account_id=ci.creator_account_id)
   AND NOT EXISTS(SELECT 1 FROM account_block b WHERE
      (b.blocker_account_id=owner_id AND b.blocked_account_id=ci.creator_account_id)
      OR (b.blocker_account_id=ci.creator_account_id AND b.blocked_account_id=owner_id))
   AND (SELECT s.verdict FROM content_safety_assessment s WHERE s.content_id=ci.content_id AND s.sha256=u.verified_sha256
     ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1)='clean'
   AND (p_after IS NULL OR ci.content_id>p_after)
  ORDER BY ci.content_id LIMIT 26
 ), first_page AS (SELECT * FROM result ORDER BY content_id LIMIT 25)
 SELECT jsonb_build_object('referenceId',p_reference,'referenceRevision',ref.revision,'items',
  coalesce((SELECT jsonb_agg(item ORDER BY content_id) FROM first_page),'[]'::jsonb),'nextCursor',
  CASE WHEN (SELECT count(*) FROM result)>25 THEN (SELECT content_id FROM first_page ORDER BY content_id DESC LIMIT 1) END)
 INTO answer;
 RETURN answer;
END;
$$;

CREATE FUNCTION mobster_rights_claim_list(p_access bytea,p_after uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;answer jsonb;
BEGIN
 owner_id=mobster_rights_claim_owner(p_access);
 IF owner_id IS NULL THEN RETURN NULL; END IF;
 WITH result AS MATERIALIZED (
  SELECT claim_id,mobster_rights_claim_project(c) AS item FROM mobster_rights_claim c
  WHERE claimant_id=owner_id AND expires_at>clock_timestamp() AND (p_after IS NULL OR claim_id>p_after)
  ORDER BY claim_id LIMIT 26
 ), first_page AS (SELECT * FROM result ORDER BY claim_id LIMIT 25)
 SELECT jsonb_build_object('items',coalesce((SELECT jsonb_agg(item ORDER BY claim_id) FROM first_page),'[]'::jsonb),
  'nextCursor',CASE WHEN (SELECT count(*) FROM result)>25 THEN (SELECT claim_id FROM first_page ORDER BY claim_id DESC LIMIT 1) END) INTO answer;
 RETURN answer;
END;
$$;

CREATE FUNCTION mobster_rights_claim_submit(p_access bytea,p_reference uuid,p_candidate uuid,p_expected bigint,
 p_statement text,p_evidence bytea,p_attested boolean) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;v jsonb;c mobster_rights_claim%ROWTYPE;claim_count int;
BEGIN
 IF p_attested IS DISTINCT FROM true OR p_statement IS NULL OR length(btrim(p_statement)) NOT BETWEEN 1 AND 1000
  OR p_evidence IS NULL OR octet_length(p_evidence)<>32 OR p_expected IS NULL OR p_expected<1
 THEN RAISE EXCEPTION 'invalid claim'; END IF;
 owner_id=mobster_rights_claim_owner(p_access);
 IF owner_id IS NULL THEN RETURN NULL; END IF;
 v=mobster_claim_candidate_snapshot(owner_id,p_reference,p_candidate);
 IF v IS NULL THEN RETURN NULL; END IF;
 -- Recheck current bearer after locking both account and media snapshots.
 IF mobster_rights_claim_owner(p_access,true) IS DISTINCT FROM owner_id THEN RETURN NULL; END IF;
 IF (v->>'referenceRevision')::bigint<>p_expected OR encode(p_evidence,'hex')=v->>'sourceSha256' THEN
  RETURN jsonb_build_object('conflict',true); END IF;
 SELECT * INTO c FROM mobster_rights_claim WHERE claimant_id=owner_id AND reference_id=p_reference AND candidate_id=p_candidate;
 IF FOUND THEN
  IF c.state='submitted' AND c.expires_at>clock_timestamp() AND c.reference_revision=p_expected
   AND c.source_version=v->>'sourceVersion' AND c.candidate_version=v->>'candidateVersion'
   AND c.statement=btrim(p_statement) AND c.evidence_sha256=p_evidence
  THEN RETURN mobster_rights_claim_project(c); END IF;
  RETURN jsonb_build_object('conflict',true);
 END IF;
 SELECT count(*) INTO claim_count FROM (SELECT 1 FROM mobster_rights_claim WHERE claimant_id=owner_id
   AND created_at>clock_timestamp()-interval '1 day' LIMIT 10) b;
 IF claim_count>=10 THEN RETURN jsonb_build_object('limited',true); END IF;
 INSERT INTO mobster_rights_claim(claim_id,claimant_id,reference_id,candidate_id,reference_revision,source_version,candidate_version,
  rights_basis,territory,statement,evidence_sha256,attested)
 VALUES(gen_random_uuid(),owner_id,p_reference,p_candidate,p_expected,v->>'sourceVersion',v->>'candidateVersion',
  v->>'rightsBasis',v->>'territory',btrim(p_statement),p_evidence,p_attested) RETURNING * INTO c;
 RETURN mobster_rights_claim_project(c);
END;
$$;

CREATE FUNCTION mobster_rights_claim_withdraw(p_access bytea,p_claim uuid,p_expected bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;c mobster_rights_claim%ROWTYPE;
BEGIN
 owner_id=mobster_rights_claim_owner(p_access);
 IF owner_id IS NULL THEN RETURN NULL; END IF;
 PERFORM account_id FROM fluxhub_account WHERE account_id=owner_id AND account_status='active' FOR UPDATE;
 IF NOT FOUND OR mobster_rights_claim_owner(p_access,true) IS DISTINCT FROM owner_id THEN RETURN NULL; END IF;
 SELECT * INTO c FROM mobster_rights_claim WHERE claim_id=p_claim AND claimant_id=owner_id AND expires_at>clock_timestamp() FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF c.revision<>p_expected OR c.state<>'submitted' THEN RETURN jsonb_build_object('conflict',true); END IF;
 UPDATE mobster_rights_claim SET state='withdrawn',revision=revision+1,withdrawn_at=clock_timestamp()
 WHERE claim_id=p_claim AND claimant_id=owner_id RETURNING * INTO c;
 RETURN mobster_rights_claim_project(c);
END;
$$;

-- Bounded retention cleanup, independent of any claim adjudication. The
-- worker must receive only EXECUTE, not direct table access.
CREATE FUNCTION mobster_rights_claim_expire() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE removed int;
BEGIN
 WITH old AS (SELECT claim_id FROM mobster_rights_claim WHERE expires_at<=clock_timestamp()
  ORDER BY expires_at,claim_id LIMIT 100 FOR UPDATE SKIP LOCKED)
 DELETE FROM mobster_rights_claim c USING old WHERE c.claim_id=old.claim_id;
 GET DIAGNOSTICS removed=ROW_COUNT;
 RETURN removed;
END;
$$;

REVOKE ALL ON FUNCTION mobster_rights_claim_refs(bytea,uuid),mobster_rights_claim_list(bytea,uuid),
 mobster_rights_claim_candidates(bytea,uuid,uuid),
 mobster_rights_claim_submit(bytea,uuid,uuid,bigint,text,bytea,boolean),
 mobster_rights_claim_withdraw(bytea,uuid,bigint),mobster_rights_claim_expire() FROM PUBLIC;

-- Revoke named default-privilege grants as well as PUBLIC. Rollout grants
-- only the public-facing exact functions to the API, expiry to its maintainer.
DO $$
DECLARE f record;
BEGIN
 FOR f IN SELECT p.oid::regprocedure AS signature,r.rolname FROM pg_catalog.pg_proc p
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
 WHERE p.pronamespace=(SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=current_schema())
 AND p.proname IN ('mobster_rights_claim_owner','mobster_claim_candidate_snapshot','mobster_claim_reference_current',
   'mobster_rights_claim_project','mobster_rights_claim_refs','mobster_rights_claim_candidates','mobster_rights_claim_list',
   'mobster_rights_claim_submit','mobster_rights_claim_withdraw','mobster_rights_claim_expire')
 AND a.grantee<>p.proowner
 LOOP EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I CASCADE',f.signature,f.rolname); END LOOP;
END $$;
