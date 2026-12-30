-- Irreversible legacy reviewer retirement, not activated by migration.
-- Keep ordinary consumer reports, self-owned content controls and host
-- permissions intact. A recovery lock must never resurrect consumer admin.
CREATE TABLE mobster_legacy_review_retirement (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 verified_owner_id uuid NOT NULL,
 retired_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 change_ref text NOT NULL CHECK(length(btrim(change_ref)) BETWEEN 1 AND 256)
);
REVOKE ALL ON mobster_legacy_review_retirement FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
 FOR grantee_name IN
   SELECT DISTINCT r.rolname FROM pg_catalog.pg_class t
   CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
   JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
   WHERE t.oid='mobster_legacy_review_retirement'::regclass AND a.grantee<>t.relowner
 LOOP
   EXECUTE format('REVOKE ALL ON TABLE mobster_legacy_review_retirement FROM %I CASCADE',grantee_name);
 END LOOP;
END $$;
CREATE FUNCTION mobster_legacy_retirement_owner_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path FROM CURRENT AS $$
BEGIN
 IF current_user<>session_user OR NOT EXISTS(
     SELECT 1 FROM pg_catalog.pg_class t JOIN pg_catalog.pg_roles r ON t.relowner=r.oid
     WHERE t.oid='mobster_operator_authority'::regclass AND r.rolname=session_user)
   OR NOT EXISTS(SELECT 1 FROM mobster_operator_authority
                 WHERE singleton AND account_id=NEW.verified_owner_id AND NOT enabled)
 THEN
   RAISE EXCEPTION 'offline verified authority owner required' USING ERRCODE='42501';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_legacy_retirement_guard BEFORE INSERT ON mobster_legacy_review_retirement
 FOR EACH ROW EXECUTE FUNCTION mobster_legacy_retirement_owner_guard();
CREATE TRIGGER mobster_legacy_retirement_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_legacy_review_retirement
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();

-- Boolean-only projections; no identity or secret is exposed to runtime.
CREATE FUNCTION mobster_legacy_review_retired() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
 SELECT EXISTS(SELECT 1 FROM mobster_legacy_review_retirement WHERE singleton)
$$;
CREATE FUNCTION mobster_legacy_review_allowed() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path FROM CURRENT AS $$
 SELECT NOT EXISTS(SELECT 1 FROM mobster_legacy_review_retirement WHERE singleton)
   AND NOT EXISTS(SELECT 1 FROM mobster_operator_authority WHERE singleton AND enabled)
$$;
CREATE FUNCTION mobster_operator_enable_after_retirement() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
 IF NEW.enabled AND NOT EXISTS(
    SELECT 1 FROM mobster_legacy_review_retirement WHERE singleton AND verified_owner_id=NEW.account_id)
 THEN RAISE EXCEPTION 'legacy reviewer retirement required before operator activation' USING ERRCODE='42501'; END IF;
 RETURN NEW;
END;
$$;
REVOKE ALL ON FUNCTION mobster_operator_enable_after_retirement() FROM PUBLIC;
CREATE TRIGGER mobster_operator_retirement_gate BEFORE INSERT OR UPDATE OF enabled ON mobster_operator_authority
 FOR EACH ROW EXECUTE FUNCTION mobster_operator_enable_after_retirement();

-- All current and future legacy reviewer SELECTs share this DB-level gate,
-- including rights/download-policy paths outside /moderation. Force the
-- restricted runtime and table owner through it. No public or runtime role
-- can create a moderator; the old migration owner can manage old rows only
-- before retirement. The FK account deletion lifecycle is unchanged.
ALTER TABLE fluxhub_moderator ENABLE ROW LEVEL SECURITY;
ALTER TABLE fluxhub_moderator FORCE ROW LEVEL SECURITY;
CREATE POLICY mobster_legacy_review_read ON fluxhub_moderator FOR SELECT
 USING (mobster_legacy_review_allowed());
CREATE FUNCTION mobster_legacy_role_owner() RETURNS boolean
LANGUAGE sql STABLE SET search_path FROM CURRENT AS $$
 SELECT current_user=session_user AND EXISTS(
    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_roles r ON c.relowner=r.oid
    WHERE c.oid='fluxhub_moderator'::regclass AND r.rolname=session_user)
$$;
CREATE POLICY mobster_legacy_review_insert ON fluxhub_moderator FOR INSERT
 WITH CHECK (mobster_legacy_role_owner() AND mobster_legacy_review_allowed());
CREATE POLICY mobster_legacy_review_update ON fluxhub_moderator FOR UPDATE
 USING (mobster_legacy_role_owner() AND mobster_legacy_review_allowed())
 WITH CHECK (mobster_legacy_role_owner() AND mobster_legacy_review_allowed());
CREATE POLICY mobster_legacy_review_delete ON fluxhub_moderator FOR DELETE
 USING (mobster_legacy_role_owner() AND mobster_legacy_review_allowed());
