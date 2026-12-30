-- Append-only operator security events. Never store credentials, raw IPs,
-- private messages or request bodies. Grant runtime INSERT only; separate
-- read access may be scoped later. DB owner is the recovery custodian, not
-- a tamper-proof external log service.
CREATE TABLE mobster_operator_audit (
    event_id uuid PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    event_type text NOT NULL CHECK (event_type IN ('login_options','login_verify','session_challenge','refresh','step_up','session_read','logout')),
    outcome text NOT NULL CHECK (outcome IN ('success','denied')),
    actor_id uuid,
    session_id uuid,
    CHECK (actor_id IS NULL OR session_id IS NOT NULL)
);
CREATE INDEX mobster_operator_audit_recent ON mobster_operator_audit(occurred_at DESC,event_id);
REVOKE ALL ON mobster_operator_audit FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
    FOR grantee_name IN
        SELECT DISTINCT r.rolname
        FROM pg_catalog.pg_class t
        CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
        JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
        WHERE t.oid='mobster_operator_audit'::regclass AND a.grantee<>t.relowner
    LOOP
        EXECUTE format('REVOKE ALL ON TABLE mobster_operator_audit FROM %I CASCADE',grantee_name);
    END LOOP;
END $$;
CREATE FUNCTION mobster_operator_audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'operator audit is append only';
END;
$$;
CREATE TRIGGER mobster_operator_audit_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON mobster_operator_audit
 FOR EACH STATEMENT EXECUTE FUNCTION mobster_operator_audit_immutable();
