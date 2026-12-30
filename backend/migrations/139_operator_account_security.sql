-- Owner-only account security controls. No credentials, contact details,
-- hidden posts, session identifiers or impersonation are exposed.
CREATE TABLE mobster_operator_account_control (
 account_id uuid PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 revision bigint NOT NULL CHECK(revision>0),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE mobster_operator_account_security_event (
 action_id uuid PRIMARY KEY,
 target_account_id uuid NOT NULL,
 actor_id uuid NOT NULL,
 session_id uuid NOT NULL,
 revision bigint NOT NULL CHECK(revision>0),
 reason_code text NOT NULL CHECK(reason_code IN ('reported_compromise','account_owner_request','credential_risk')),
 sessions_revoked integer NOT NULL CHECK(sessions_revoked BETWEEN 0 AND 256),
 continuations_revoked integer NOT NULL CHECK(continuations_revoked BETWEEN 0 AND 256),
 reset_tickets_revoked integer NOT NULL CHECK(reset_tickets_revoked BETWEEN 0 AND 256),
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(target_account_id,revision)
);
CREATE TRIGGER mobster_operator_account_event_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_operator_account_security_event
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();
REVOKE ALL ON mobster_operator_account_control,mobster_operator_account_security_event FROM PUBLIC;

CREATE FUNCTION mobster_operator_account_project(p_id uuid,p_owner uuid) RETURNS jsonb
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE v jsonb;
BEGIN
 SELECT jsonb_build_object('accountId',a.account_id,'username',a.username,'accountStatus',a.account_status,
   'createdAt',a.created_at,'privacyMode',COALESCE(p.account_mode,'public'),'revision',COALESCE(k.revision,0),
   'authenticatorEnabled',EXISTS(SELECT 1 FROM mobster_auth_factor f WHERE f.account_id=a.account_id AND f.purpose='consumer' AND f.state='active'),
   'passkeyCount',least(256,(SELECT count(*) FROM (SELECT 1 FROM fluxhub_passkey_credential q WHERE q.account_id=a.account_id AND q.revoked_at IS NULL LIMIT 257) bounded)),
   'passkeyCountAtLeast',(SELECT count(*) FROM (SELECT 1 FROM fluxhub_passkey_credential q WHERE q.account_id=a.account_id AND q.revoked_at IS NULL LIMIT 257) bounded)>256,
   'unrevokedSessions',least(256,(SELECT count(*) FROM (SELECT 1 FROM fluxhub_auth_session x WHERE x.account_id=a.account_id AND x.revoked_at IS NULL LIMIT 257) bounded)),
   'sessionCountAtLeast',(SELECT count(*) FROM (SELECT 1 FROM fluxhub_auth_session x WHERE x.account_id=a.account_id AND x.revoked_at IS NULL LIMIT 257) bounded)>256)
 INTO v FROM fluxhub_account a LEFT JOIN mobster_account_privacy p ON p.account_id=a.account_id
 LEFT JOIN mobster_operator_account_control k ON k.account_id=a.account_id
 WHERE a.account_id=p_id AND a.account_id<>p_owner AND a.account_status IN ('active','suspended');
 RETURN v;
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_account_project(uuid,uuid) FROM PUBLIC;

CREATE FUNCTION mobster_operator_account_lookup(p_session uuid,p_access bytea,p_username text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;target_id uuid;
BEGIN
 IF p_username !~ '^[a-z0-9_]{3,32}$' THEN RAISE EXCEPTION 'invalid account lookup'; END IF;
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'GET','/v1/admin/accounts?username='||p_username,''::bytea,false);
 SELECT account_id INTO target_id FROM fluxhub_account WHERE username=p_username AND account_id<>owner_id AND account_status IN ('active','suspended');
 RETURN mobster_operator_account_project(target_id,owner_id);
END;
$$;

CREATE FUNCTION mobster_operator_account_detail(p_session uuid,p_access bytea,p_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'GET','/v1/admin/accounts/'||p_id::text,''::bytea,false);
 RETURN mobster_operator_account_project(p_id,owner_id);
END;
$$;

CREATE FUNCTION mobster_operator_account_revoke_sessions(p_session uuid,p_access bytea,p_id uuid,p_body bytea) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;v jsonb;expected bigint;current_rev bigint;reason text;v_action_id uuid:=gen_random_uuid();
 session_count integer;challenge_count integer;reset_count integer;
BEGIN
 owner_id=mobster_operator_appeal_admitted(p_session,p_access,'POST','/v1/admin/accounts/'||p_id::text||'/session-revocation',p_body,true);
 v=convert_from(p_body,'UTF8')::jsonb;expected=(v->>'expectedRevision')::bigint;reason=v->>'reasonCode';
 IF expected IS NULL OR expected<0 OR expected>=9223372036854775807 OR reason IS NULL
    OR reason NOT IN ('reported_compromise','account_owner_request','credential_risk')
    OR v<>jsonb_build_object('expectedRevision',expected,'reasonCode',reason,'action','revoke_consumer_sessions')
 THEN RAISE EXCEPTION 'invalid security action'; END IF;
 IF p_id=owner_id THEN RETURN NULL; END IF;
 -- Native auth serializes security changes by account lock.
 PERFORM account_id FROM fluxhub_account WHERE account_id=p_id AND account_status='active' FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT COALESCE((SELECT revision FROM mobster_operator_account_control WHERE account_id=p_id FOR UPDATE),0) INTO current_rev;
 IF expected<>current_rev THEN RETURN jsonb_build_object('conflict',true); END IF;
 SELECT count(*) INTO session_count FROM (SELECT 1 FROM fluxhub_auth_session WHERE account_id=p_id AND revoked_at IS NULL LIMIT 257) bounded;
 SELECT count(*) INTO challenge_count FROM (SELECT 1 FROM mobster_factor_challenge WHERE account_id=p_id AND purpose='consumer' AND consumed_at IS NULL LIMIT 257) bounded;
 SELECT count(*) INTO reset_count FROM (SELECT 1 FROM mobster_factor_reset_ticket WHERE account_id=p_id LIMIT 257) bounded;
 IF greatest(session_count,challenge_count,reset_count)>256 THEN RETURN jsonb_build_object('conflict',true); END IF;
 -- Revoke only existing consumer sessions and continuations. Parent session
 -- revocation already invalidates refresh tokens. No password/factor reset,
 -- role, profile, privacy, account status or content mutation.
 UPDATE fluxhub_auth_session SET revoked_at=clock_timestamp() WHERE account_id=p_id AND revoked_at IS NULL;
 IF NOT FOUND AND session_count>0 THEN RAISE EXCEPTION 'sessions changed'; END IF;
 GET DIAGNOSTICS session_count = ROW_COUNT;
 UPDATE mobster_factor_challenge SET consumed_at=clock_timestamp() WHERE account_id=p_id AND purpose='consumer' AND consumed_at IS NULL;
 GET DIAGNOSTICS challenge_count = ROW_COUNT;
 DELETE FROM mobster_factor_reset_ticket WHERE account_id=p_id;
 GET DIAGNOSTICS reset_count = ROW_COUNT;
 IF greatest(session_count,challenge_count,reset_count)>256 THEN RAISE EXCEPTION 'security action bound changed'; END IF;
 INSERT INTO mobster_operator_account_control(account_id,revision) VALUES(p_id,current_rev+1)
 ON CONFLICT(account_id) DO UPDATE SET revision=excluded.revision,updated_at=clock_timestamp();
 INSERT INTO mobster_operator_account_security_event(action_id,target_account_id,actor_id,session_id,revision,reason_code,sessions_revoked,continuations_revoked,reset_tickets_revoked)
 VALUES(v_action_id,p_id,owner_id,p_session,current_rev+1,reason,session_count,challenge_count,reset_count);
 RETURN jsonb_build_object('accountId',p_id,'revision',current_rev+1,'actionId',v_action_id,'action','revoke_consumer_sessions',
    'sessionsRevoked',session_count,'continuationsRevoked',challenge_count,'resetTicketsRevoked',reset_count);
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_account_lookup(uuid,bytea,text),mobster_operator_account_detail(uuid,bytea,uuid),
 mobster_operator_account_revoke_sessions(uuid,bytea,uuid,bytea) FROM PUBLIC;
-- Explicit EXECUTE-only runtime grants at rollout, no credential-table grants
-- for these handlers and no direct account lifecycle mutation.

ALTER TABLE mobster_operator_audit DROP CONSTRAINT operator_audit_event_types;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_event_types CHECK (
 event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout',
 'owner_provisioned','owner_recovery_locked','overview_read','health_read','case_list','case_read','case_triage','case_evidence','case_decision',
 'reference_list','reference_read','reference_register','reference_action','reference_matches',
 'appeal_list','appeal_read','appeal_evidence','appeal_decision','operations_read',
 'case_media_grant','case_media_range_reserved','case_media_range_ready','case_media_review_confirmed',
 'account_lookup','account_read','account_sessions_revoke'));
ALTER TABLE mobster_operator_audit ADD COLUMN account_target_id uuid;
ALTER TABLE mobster_operator_audit ADD CONSTRAINT operator_audit_account_shape CHECK (
 (event_type IN ('account_lookup','account_read','account_sessions_revoke') AND outcome='success' AND account_target_id IS NOT NULL AND actor_id IS NOT NULL AND session_id IS NOT NULL)
 OR (NOT(event_type IN ('account_lookup','account_read','account_sessions_revoke') AND outcome='success') AND account_target_id IS NULL));
