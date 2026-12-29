"""Explicit, isolated self-host PostgreSQL administration.

No production source DSN, cloud API, or automatic migration from the runtime.
The portable stack supplies only the private Compose hostname and mounted secrets.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .migrations import apply_migrations, migration_status
from .runtime_preflight import inspect_runtime

HOST = "postgres"
DATABASES = ("mobster", "mobster_rehearsal_restore")
ADMIN = "postgres"
OWNER = "mobster_migrator"
RUNTIME = "mobster_runtime"
SECRET_NAMES = {
    ADMIN: "pg_admin_password",
    OWNER: "pg_migrator_password",
    RUNTIME: "pg_runtime_password",
}


def secret(role):
    value = Path("/run/secrets", SECRET_NAMES[role]).read_text(encoding="utf-8").rstrip("\r\n")
    if len(value) < 32 or any(c.isspace() for c in value):
        raise ValueError("invalid portable database secret")
    return value


def connect(role, database="mobster"):
    import psycopg
    if database not in DATABASES or role not in SECRET_NAMES:
        raise ValueError("invalid portable database target")
    return psycopg.connect(host=HOST, port=5432, dbname=database, user=role,
                           password=secret(role), connect_timeout=10)


def check_server(db):
    version, encoding = db.execute(
        "SELECT current_setting('server_version_num')::int,current_setting('server_encoding')"
    ).fetchone()
    if not 180000 <= version < 190000 or encoding != "UTF8":
        raise RuntimeError("requires PostgreSQL 18 with UTF8")
    if not db.execute("SELECT EXISTS(SELECT 1 FROM pg_collation WHERE collname='und-x-icu')").fetchone()[0]:
        raise RuntimeError("requires ICU collation")
    return version


def bootstrap():
    """Only a new empty cluster; never reuse or overwrite existing logins."""
    from psycopg import sql
    passwords = {role: secret(role) for role in SECRET_NAMES}
    if len(set(passwords.values())) != len(passwords):
        raise ValueError("database secrets must be independent")
    with connect(ADMIN) as db:
        check_server(db)
        if db.execute("""SELECT EXISTS(SELECT 1 FROM pg_class c
             JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'
             AND c.relkind IN ('r','p','v','m','S','f'))""").fetchone()[0]:
            raise RuntimeError("bootstrap refused: nonempty database")
        if db.execute("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname IN (%s,%s))",
                      (OWNER, RUNTIME)).fetchone()[0]:
            raise RuntimeError("bootstrap refused: existing login")
        for role in (OWNER, RUNTIME):
            db.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB "
                               "NOREPLICATION NOBYPASSRLS PASSWORD {}").format(
                                   sql.Identifier(role), sql.Literal(passwords[role])))
        db.execute(sql.SQL("REVOKE ALL ON DATABASE mobster FROM PUBLIC"))
        db.execute(sql.SQL("GRANT CONNECT,CREATE,TEMPORARY ON DATABASE mobster TO {}").format(sql.Identifier(OWNER)))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE mobster TO {}").format(sql.Identifier(RUNTIME)))
        db.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(OWNER)))
        db.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    return {"bootstrapped": True}


def grant_runtime(db):
    """Reapply only runtime CRUD; operator and migration tables stay read-only."""
    from psycopg import sql
    role = sql.Identifier(RUNTIME)
    db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
    db.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(role))
    db.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO {}").format(role))
    db.execute(sql.SQL("GRANT SELECT,USAGE ON ALL SEQUENCES IN SCHEMA public TO {}").format(role))
    db.execute(sql.SQL("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {}").format(role))
    db.execute(sql.SQL("REVOKE ALL ON TABLE mobster_feature_activation,fluxhub_schema_migration FROM {}").format(role))
    db.execute(sql.SQL("GRANT SELECT ON TABLE mobster_feature_activation,fluxhub_schema_migration TO {}").format(role))


def migrate(database):
    with connect(OWNER, database) as db:
        check_server(db)
        versions = apply_migrations(db)
        grant_runtime(db)
        status = migration_status(db)
        if not status["ready"]:
            raise RuntimeError("migration ledger not ready")
    return {"applied": versions, "schema": status["appliedVersion"]}


def verify_connection(db):
    version = check_server(db)
    with db.cursor() as cur:
        report = inspect_runtime(cur)
    schema = migration_status(db)
    vector_available = db.execute("SELECT EXISTS(SELECT 1 FROM pg_available_extensions WHERE name='vector')").fetchone()[0]
    report.update(postgresVersion=version, schema=schema["appliedVersion"],
                  schemaReady=schema["ready"], vectorAvailable=bool(vector_available))
    report["ready"] = report["ready"] and schema["ready"]
    return report


def validate_runtime_dsn(dsn):
    from psycopg.conninfo import conninfo_to_dict
    options = conninfo_to_dict(dsn)
    # An accidentally copied Neon DSN must fail before any network connection.
    if (options.get("host"), options.get("dbname"), options.get("user")) != (HOST, "mobster", RUNTIME):
        raise ValueError("runtime DSN must target the private portable database")
    if options.get("port", "5432") != "5432" or any(
            options.get(key) for key in ("hostaddr", "service", "options")):
        raise ValueError("runtime DSN contains an unsupported target override")
    if not options.get("password"):
        raise ValueError("runtime DSN requires authentication")


def check_api():
    import psycopg
    dsn = os.environ.get("DATABASE_URL", "")
    if any(os.environ.get(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS", "PGPORT")):
        raise ValueError("libpq target overrides are forbidden")
    validate_runtime_dsn(dsn)
    with psycopg.connect(dsn, connect_timeout=10) as db:
        return verify_connection(db)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("bootstrap", "migrate", "verify", "check-api"))
    parser.add_argument("--database", choices=DATABASES, default="mobster")
    args = parser.parse_args()
    if args.action in ("bootstrap", "check-api") and args.database != "mobster":
        parser.error("invalid action/database combination")
    try:
        if args.action == "bootstrap":
            result = bootstrap()
        elif args.action == "migrate":
            result = migrate(args.database)
        elif args.action == "verify":
            with connect(RUNTIME, args.database) as db:
                result = verify_connection(db)
        else:
            result = check_api()
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("ready", True) else 1
    except Exception as exc:
        # SQL/DSN exceptions may contain sensitive details; do not print them.
        report = {"ready": False, "errorType": type(exc).__name__}
        if (args.action in ("migrate", "verify") and
                os.environ.get("MOBSTER_PORTABLE_REHEARSAL") == "synthetic-ci-only"):
            report["sqlstate"] = getattr(exc, "sqlstate", None)
            report["diagnostic"] = getattr(getattr(exc, "diag", None), "message_primary", None)
        print(json.dumps(report))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
