"""Read-only preflight of the actual runtime login; no secrets or user rows."""
from __future__ import annotations

_CHECKS = (
    "independentLogin", "noElevatedRole", "noSchemaCreate", "contentRls",
    "activationReadOnly", "migrationLedgerReadOnly", "contentNotOwned",
)

# Check both effective/session users and inherited membership. A service login
# must never be a migration owner, even if SET ROLE looks restricted.
_SQL = """
WITH identities AS (
  SELECT oid,rolcanlogin,rolsuper,rolcreaterole,rolbypassrls,rolcreatedb,rolreplication
  FROM pg_catalog.pg_roles
  WHERE rolname IN (current_user,session_user)
    OR pg_catalog.pg_has_role(current_user,oid,'MEMBER')
    OR pg_catalog.pg_has_role(session_user,oid,'MEMBER')
), objects AS (
  SELECT pg_catalog.to_regclass('content_item') AS content,
         pg_catalog.to_regclass('mobster_feature_activation') AS activation,
         pg_catalog.to_regclass('fluxhub_schema_migration') AS ledger
), owned AS (
  SELECT coalesce(bool_or(pg_catalog.pg_has_role(i.oid,c.relowner,'MEMBER')),true) AS has_owner
  FROM objects o JOIN pg_catalog.pg_class c ON c.oid=o.content
  CROSS JOIN identities i
)
SELECT current_user=session_user AND EXISTS(SELECT 1 FROM identities WHERE rolcanlogin) AS independent_login,
       NOT EXISTS(SELECT 1 FROM identities WHERE rolsuper OR rolcreaterole OR rolbypassrls OR rolcreatedb OR rolreplication) AS no_elevated_role,
       NOT pg_catalog.has_schema_privilege(current_user,current_schema(),'CREATE')
          AND NOT pg_catalog.has_schema_privilege(session_user,current_schema(),'CREATE') AS no_schema_create,
       o.content IS NOT NULL AND coalesce(pg_catalog.row_security_active(o.content),false)
          AND EXISTS(SELECT 1 FROM pg_catalog.pg_class WHERE oid=o.content AND relrowsecurity AND relforcerowsecurity) AS content_rls,
       o.activation IS NOT NULL AND pg_catalog.has_table_privilege(current_user,o.activation,'SELECT')
          AND NOT EXISTS(SELECT 1 FROM identities i WHERE
              pg_catalog.has_table_privilege(i.oid,o.activation,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
              OR pg_catalog.has_any_column_privilege(i.oid,o.activation,'INSERT,UPDATE,REFERENCES')) AS activation_read_only,
       o.ledger IS NOT NULL AND pg_catalog.has_table_privilege(current_user,o.ledger,'SELECT')
          AND NOT EXISTS(SELECT 1 FROM identities i WHERE
              pg_catalog.has_table_privilege(i.oid,o.ledger,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
              OR pg_catalog.has_any_column_privilege(i.oid,o.ledger,'INSERT,UPDATE,REFERENCES')) AS migration_ledger_read_only,
       o.content IS NOT NULL AND NOT owned.has_owner AS content_not_owned
FROM objects o CROSS JOIN owned
"""


def inspect_runtime(cursor):
    """Return only booleans. Missing schema or unavailable DB fails closed.

    The savepoint avoids poisoning a caller's transaction on partial deployment.
    This is an operational check, not a replacement for authorization or tests.
    """
    checks = dict.fromkeys(_CHECKS,False)
    try:
        with cursor.connection.transaction():
            cursor.execute(_SQL)
            row=cursor.fetchone()
        if row and len(row)==len(_CHECKS):
            checks=dict(zip(_CHECKS,(value is True for value in row)))
    except Exception:
        pass
    return {"ready":all(checks.values()),"checks":checks}


def readiness_result(*, database, schema, storage, passkeys, restricted_role,
                     require_restricted_role=False):
    """Keep legacy readiness compatible; portable admission requires the actual ACL."""
    dependencies = {
        "database": database is True,
        "schema": schema is True,
        "passkeyConfiguration": passkeys is True,
        "objectStorage": storage is True,
        "restrictedRuntime": restricted_role is True,
    }
    required = ("database", "schema", "passkeyConfiguration", "objectStorage")
    if require_restricted_role:
        required += ("restrictedRuntime",)
    ready = all(dependencies[key] for key in required)
    return ("200 OK" if ready else "503 Service Unavailable",
            {"status": "ready" if ready else "not_ready", "dependencies": dependencies})


def main():
    import json
    import os
    import psycopg
    from .migrations import migration_status
    dsn=os.environ.get("DATABASE_URL","").strip()
    if not dsn:
        print(json.dumps({"ready":False,"reason":"runtime_database_url_missing"}))
        return 2
    try:
        with psycopg.connect(dsn,connect_timeout=10) as db:
            db.execute("SET TRANSACTION READ ONLY")
            with db.cursor() as cursor:
                report=inspect_runtime(cursor)
            report["schemaReady"]=bool(migration_status(db)["ready"])
            report["ready"]=report["ready"] and report["schemaReady"]
    except Exception:
        report={"ready":False,"reason":"runtime_database_unavailable"}
    print(json.dumps(report,sort_keys=True))
    return 0 if report["ready"] else 1


if __name__=="__main__":
    raise SystemExit(main())
