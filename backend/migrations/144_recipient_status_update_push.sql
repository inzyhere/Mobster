-- Generic account-status/rights-claim update hints. No social actor, case,
-- statement, policy, reason or destination exposed to the push provider.
CREATE TABLE mobster_status_push_event (
 event_id uuid PRIMARY KEY,
 recipient_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 route_kind text NOT NULL CHECK(route_kind IN ('account_status','rights_claims')),
 source_event_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT(clock_timestamp()+interval '15 minutes'),
 UNIQUE(route_kind,source_event_id)
);
CREATE INDEX mobster_status_push_event_expiry ON mobster_status_push_event(expires_at,event_id);
CREATE TABLE mobster_status_push_job (
 event_id uuid NOT NULL REFERENCES mobster_status_push_event(event_id) ON DELETE CASCADE,
 recipient_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
 binding_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT(clock_timestamp()+interval '15 minutes'),
 available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 attempts int NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
 lease_id uuid,lease_until timestamptz,
 outcome text CHECK(outcome IN ('accepted','suppressed','expired','unregistered','rejected','exhausted')),
 finished_at timestamptz,
 PRIMARY KEY(event_id,binding_id),
 CHECK((lease_id IS NULL)=(lease_until IS NULL)),
 CHECK((outcome IS NULL)=(finished_at IS NULL)),
 CHECK(outcome IS NULL OR lease_id IS NULL)
);
REVOKE ALL ON mobster_status_push_event,mobster_status_push_job FROM PUBLIC;
CREATE INDEX mobster_status_push_ready ON mobster_status_push_job(available_at,event_id,binding_id) WHERE outcome IS NULL;
CREATE INDEX mobster_status_push_pending_expiry ON mobster_status_push_job(expires_at) WHERE outcome IS NULL;

CREATE FUNCTION mobster_status_push_enqueue(p_recipient uuid,p_route text,p_source uuid) RETURNS void
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
DECLARE eid uuid:=gen_random_uuid();expiry timestamptz;
BEGIN
 INSERT INTO mobster_status_push_event(event_id,recipient_id,route_kind,source_event_id) VALUES(eid,p_recipient,p_route,p_source)
 ON CONFLICT(route_kind,source_event_id) DO NOTHING RETURNING expires_at INTO expiry;
 IF NOT FOUND THEN RETURN; END IF;
 INSERT INTO mobster_status_push_job(event_id,recipient_id,binding_id,expires_at)
 SELECT eid,p_recipient,d.binding_id,expiry FROM mobster_push_device d JOIN fluxhub_auth_session s USING(session_id)
 JOIN fluxhub_account a ON a.account_id=s.account_id
 WHERE s.account_id=p_recipient AND s.revoked_at IS NULL AND a.account_status='active'
  AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
  AND EXISTS(SELECT 1 FROM fluxhub_auth_refresh_token r WHERE r.session_id=s.session_id
   AND r.revoked_at IS NULL AND r.consumed_at IS NULL AND r.expires_at>now())
 ORDER BY d.last_registered_at DESC,d.binding_id LIMIT 16 ON CONFLICT DO NOTHING;
END;
$$;
REVOKE ALL ON FUNCTION mobster_status_push_enqueue(uuid,text,uuid) FROM PUBLIC;

CREATE FUNCTION mobster_status_push_appeal_trigger() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 PERFORM mobster_status_push_enqueue(NEW.recipient_id,'account_status',NEW.appeal_id);
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION mobster_status_push_appeal_trigger() FROM PUBLIC;
CREATE TRIGGER mobster_status_push_appeal_insert AFTER INSERT ON mobster_moderation_appeal_resolution
 FOR EACH ROW EXECUTE FUNCTION mobster_status_push_appeal_trigger();

CREATE FUNCTION mobster_status_push_claim_trigger() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE recipient uuid;
BEGIN
 SELECT claimant_id INTO recipient FROM mobster_rights_claim WHERE claim_id=NEW.claim_id AND revision=NEW.claim_revision
  AND state='submitted' AND expires_at>clock_timestamp();
 IF recipient IS NOT NULL THEN PERFORM mobster_status_push_enqueue(recipient,'rights_claims',NEW.event_id); END IF;
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION mobster_status_push_claim_trigger() FROM PUBLIC;
CREATE TRIGGER mobster_status_push_claim_insert AFTER INSERT ON mobster_operator_claim_event
 FOR EACH ROW EXECUTE FUNCTION mobster_status_push_claim_trigger();

CREATE FUNCTION mobster_status_push_claim_withdraw_trigger() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 IF OLD.state='submitted' AND NEW.state='withdrawn' THEN
  UPDATE mobster_status_push_job j SET outcome='suppressed',finished_at=clock_timestamp(),lease_id=NULL,lease_until=NULL
   FROM mobster_status_push_event e JOIN mobster_operator_claim_event s ON s.event_id=e.source_event_id
   WHERE j.event_id=e.event_id AND e.route_kind='rights_claims' AND s.claim_id=NEW.claim_id
    AND e.recipient_id=NEW.claimant_id AND j.recipient_id=NEW.claimant_id AND j.outcome IS NULL;
 END IF;
 RETURN NULL;
END;
$$;
REVOKE ALL ON FUNCTION mobster_status_push_claim_withdraw_trigger() FROM PUBLIC;
CREATE TRIGGER mobster_status_push_claim_withdraw AFTER UPDATE OF state ON mobster_rights_claim
 FOR EACH ROW EXECUTE FUNCTION mobster_status_push_claim_withdraw_trigger();

-- The current recipient's exact bearer/binding is the only route resolver.
-- An appeal or claim that was erased, withdrawn or superseded cannot yield a
-- display authorization even if FCM accepted an earlier opaque hint.
CREATE FUNCTION mobster_status_push_destination(p_access bytea,p_event uuid,p_binding uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE owner_id uuid;e mobster_status_push_event%ROWTYPE;
BEGIN
 owner_id=mobster_rights_claim_owner(p_access);
 IF owner_id IS NULL THEN RETURN NULL; END IF;
 SELECT x.* INTO e FROM mobster_status_push_event x
 JOIN mobster_status_push_job j ON j.event_id=x.event_id AND j.recipient_id=x.recipient_id AND j.binding_id=p_binding
 JOIN mobster_push_device d ON d.binding_id=j.binding_id
 JOIN fluxhub_auth_session s ON s.session_id=d.session_id AND s.account_id=x.recipient_id
 WHERE x.event_id=p_event AND x.recipient_id=owner_id AND x.expires_at+interval '5 minutes'>clock_timestamp()
   AND s.access_token_sha256=p_access AND s.revoked_at IS NULL AND s.access_expires_at>clock_timestamp()
   AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)
   AND (j.outcome IS NULL OR j.outcome='accepted');
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF e.route_kind='account_status' THEN
  IF NOT EXISTS(SELECT 1 FROM mobster_moderation_appeal_resolution a WHERE a.appeal_id=e.source_event_id AND a.recipient_id=owner_id)
   THEN RETURN NULL; END IF;
 ELSE
  IF NOT EXISTS(SELECT 1 FROM mobster_operator_claim_event a JOIN mobster_rights_claim c ON c.claim_id=a.claim_id
   WHERE a.event_id=e.source_event_id AND c.claimant_id=owner_id AND c.state='submitted' AND c.revision=a.claim_revision
   AND c.expires_at>clock_timestamp() AND NOT EXISTS(SELECT 1 FROM mobster_operator_claim_event b WHERE b.claim_id=a.claim_id
    AND b.review_revision>a.review_revision)) THEN RETURN NULL; END IF;
 END IF;
 RETURN jsonb_build_object('destination',e.route_kind);
END;
$$;
REVOKE ALL ON FUNCTION mobster_status_push_destination(bytea,uuid,uuid) FROM PUBLIC;

-- Fixed bounded retention batch; only opaque hints and delivery metadata.
CREATE FUNCTION mobster_status_push_expire() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE removed integer;
BEGIN
 WITH old AS (SELECT event_id FROM mobster_status_push_event WHERE expires_at+interval '1 day'<=clock_timestamp()
   ORDER BY expires_at,event_id LIMIT 100 FOR UPDATE SKIP LOCKED)
 DELETE FROM mobster_status_push_event e USING old WHERE e.event_id=old.event_id;
 GET DIAGNOSTICS removed=ROW_COUNT;
 RETURN removed;
END;
$$;
REVOKE ALL ON FUNCTION mobster_status_push_expire() FROM PUBLIC;
-- Strip named default privileges. Existing worker gets explicit scoped
-- SELECT/UPDATE on jobs; API and maintainer get only exact EXECUTE functions.
DO $$
DECLARE x record;
BEGIN
 FOR x IN SELECT t.oid::regclass AS tab,r.rolname FROM pg_catalog.pg_class t
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
 WHERE t.oid IN ('mobster_status_push_event'::regclass,'mobster_status_push_job'::regclass) AND a.grantee<>t.relowner
 LOOP EXECUTE format('REVOKE ALL ON TABLE %s FROM %I CASCADE',x.tab,x.rolname); END LOOP;
 FOR x IN SELECT p.oid::regprocedure AS signature,r.rolname FROM pg_catalog.pg_proc p
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
 WHERE p.pronamespace=(SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=current_schema())
 AND p.proname IN ('mobster_status_push_enqueue','mobster_status_push_appeal_trigger','mobster_status_push_claim_trigger',
 'mobster_status_push_claim_withdraw_trigger','mobster_status_push_destination','mobster_status_push_expire')
 AND a.grantee<>p.proowner
 LOOP EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I CASCADE',x.signature,x.rolname); END LOOP;
END $$;
