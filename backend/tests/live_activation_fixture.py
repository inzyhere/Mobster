"""Restricted actual LOGIN for disposable Live control integration tests only."""
import os
from pathlib import Path
import uuid

def validate_dsn(dsn):
    from psycopg.conninfo import conninfo_to_dict
    options=conninfo_to_dict(dsn)
    host=options.get("host","")
    assert options.get("dbname","").startswith("ephemeral_") and host.startswith("/") and Path(host).is_dir()
    assert "," not in host and not options.get("hostaddr") and not options.get("service")
    assert dsn not in (os.getenv("DATABASE_URL"),os.getenv("MOBSTER_DATABASE_URL"))

def runtime_login(dsn,schema,admin):
    import psycopg
    from psycopg import sql
    validate_dsn(dsn)
    role="live_runtime_"+uuid.uuid4().hex
    password=uuid.uuid4().hex+uuid.uuid4().hex
    with admin() as con:
        con.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD {}").format(
            sql.Identifier(role),sql.Literal(password)))
        con.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema),sql.Identifier(role)))
        con.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(schema),sql.Identifier(role)))
        con.execute(sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(sql.Identifier(schema),sql.Identifier(role)))
        con.execute(sql.SQL("REVOKE ALL ON mobster_feature_activation FROM {}").format(sql.Identifier(role)))
        con.execute(sql.SQL("GRANT SELECT ON mobster_feature_activation TO {}").format(sql.Identifier(role)))
    def db():
        return psycopg.connect(dsn,user=role,password=password,options="-c search_path="+schema+",public")
    def clean():
        # Caller drops schema first, removing its ACL dependencies.
        with psycopg.connect(dsn) as con:con.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
    return db,clean
