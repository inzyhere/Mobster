-- Operator release switches: activation is additive to operational proof gates.
-- Migration owner is a separate operator role, never the service's login.
CREATE TABLE mobster_feature_activation (
    feature text PRIMARY KEY CHECK (feature IN ('stories','dm','private_enrollment','live')),
    enabled boolean NOT NULL DEFAULT false,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    change_ref text CHECK (change_ref IS NULL OR length(change_ref) BETWEEN 1 AND 256),
    CONSTRAINT activation_reference_required CHECK (NOT enabled OR coalesce(length(btrim(change_ref)),0)>0)
);

INSERT INTO mobster_feature_activation(feature)
VALUES ('stories'), ('dm'), ('private_enrollment'), ('live');

-- Existing default ACLs must not endow the runtime with mutation privileges.
REVOKE ALL ON TABLE mobster_feature_activation FROM PUBLIC;
DO $$
DECLARE grantee_name name;
BEGIN
    FOR grantee_name IN
        SELECT DISTINCT r.rolname
        FROM pg_catalog.pg_class t
        CROSS JOIN LATERAL pg_catalog.aclexplode(coalesce(t.relacl,pg_catalog.acldefault('r',t.relowner))) a
        JOIN pg_catalog.pg_roles r ON r.oid=a.grantee
        WHERE t.oid='mobster_feature_activation'::regclass AND a.grantee<>t.relowner
    LOOP
        EXECUTE format('REVOKE ALL ON TABLE mobster_feature_activation FROM %I CASCADE',grantee_name);
    END LOOP;
END $$;

COMMENT ON TABLE mobster_feature_activation IS
    'Operator-owned release switches, off by default. Grant the restricted application login SELECT only. Never set proof/verification flags from this table.';
