-- Defense in depth: no new published catalogue/post row for an inactive
-- creator, even when the writer has already admitted a queued request.
-- This is not an account suspension or deletion mechanism.
CREATE FUNCTION mobster_require_active_publication_creator() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER AS $$
BEGIN
 IF NEW.publication_state <> 'published' THEN RETURN NEW; END IF;
 IF TG_OP = 'UPDATE' THEN
   IF OLD.publication_state = 'published' AND
       OLD.creator_account_id = NEW.creator_account_id THEN RETURN NEW; END IF;
 END IF;
 -- SHARE conflicts with the NO KEY UPDATE lock of account_status changes.
 -- This serializes publication with account status transitions, without
 -- blocking publications by other sessions for the same active creator.
 PERFORM 1 FROM fluxhub_account
 WHERE account_id=NEW.creator_account_id AND account_status='active'
 FOR SHARE;
 IF NOT FOUND THEN
   RAISE EXCEPTION USING ERRCODE='23514',
     MESSAGE='publication requires an active creator';
 END IF;
 RETURN NEW;
END;
$$;
-- Resolve only the trusted migration schema, not caller-controlled temp
-- objects or public search-path entries. Trigger writers need no new grant
-- on account status or permission to call this function directly.
DO $$
BEGIN
 EXECUTE format('ALTER FUNCTION mobster_require_active_publication_creator() SET search_path TO pg_catalog,%I,pg_temp',current_schema());
END $$;
REVOKE ALL ON FUNCTION mobster_require_active_publication_creator() FROM PUBLIC;
CREATE TRIGGER mobster_active_creator_publication
 BEFORE INSERT OR UPDATE OF publication_state,creator_account_id ON content_item
 FOR EACH ROW EXECUTE FUNCTION mobster_require_active_publication_creator();
CREATE TRIGGER mobster_active_creator_post_publication
 BEFORE INSERT OR UPDATE OF publication_state,creator_account_id ON social_post
 FOR EACH ROW EXECUTE FUNCTION mobster_require_active_publication_creator();
-- Do not inherit any default EXECUTE grants from existing role policy.
DO $$
DECLARE x record;
BEGIN
 FOR x IN SELECT p.oid::regprocedure AS signature,r.rolname
 FROM pg_catalog.pg_proc p
 CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
 JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
 WHERE p.oid='mobster_require_active_publication_creator()'::regprocedure
 AND a.grantee<>p.proowner
 LOOP EXECUTE format('REVOKE ALL ON FUNCTION %s FROM %I CASCADE',x.signature,x.rolname); END LOOP;
END $$;
