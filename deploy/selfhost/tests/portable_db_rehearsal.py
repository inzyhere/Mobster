"""Synthetic fixtures for disposable PostgreSQL 18 Compose CI only."""
import argparse
import os
import uuid
from mobster.portable_db import connect, verify_connection, RUNTIME, validate_runtime_dsn

ACTOR = str(uuid.UUID("a497fa08-db2d-4c3e-aa88-9092d37b7501"))
OTHER = str(uuid.UUID("a497fa08-db2d-4c3e-aa88-9092d37b7502"))
ITEM = str(uuid.UUID("a497fa08-db2d-4c3e-aa88-9092d37b7503"))

def verify(database, seed):
    from psycopg.errors import InsufficientPrivilege
    with connect(RUNTIME, database) as db:
        receipt = verify_connection(db)
        assert receipt["ready"], receipt
        assert receipt["vectorAvailable"], "pgvector package must be available; optional schema remains off"
        assert db.execute("SELECT NOT bool_or(enabled) FROM mobster_feature_activation").fetchone()[0]
        if seed:
            assert not db.execute("SELECT EXISTS(SELECT 1 FROM fluxhub_account)").fetchone()[0]
            db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,'portable_fixture_owner'),(%s,'portable_fixture_other')", (ACTOR, OTHER))
            db.execute("INSERT INTO mobster_account_privacy(account_id,account_mode) VALUES(%s,'private')", (ACTOR,))
            db.execute("SELECT set_config('mobster.viewer',%s,true)", (ACTOR,))
            db.execute("""INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title,body_text,
                visibility,publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
              VALUES(%s,%s,'social_post','text','Synthetic #Mobster','synthetic','public','published',
                'cleared','approved','clean','available',now())""", (ITEM, ACTOR))
            db.commit()
        for viewer, expected in ((OTHER, 0), (ACTOR, 1)):
            db.execute("SELECT set_config('mobster.viewer',%s,true)", (viewer,))
            assert db.execute("SELECT count(*) FROM content_item WHERE content_id=%s",
                              (ITEM,)).fetchone()[0] == expected
        assert set(db.execute("SELECT mobster_social_hashtags('#हिंदी #MOBSTER')").fetchone()[0]) == {"mobster", "हिंदी"}
        for query in ("UPDATE mobster_feature_activation SET enabled=true", "UPDATE fluxhub_schema_migration SET checksum=NULL",
                      "UPDATE mobster_operator_authority SET enabled=true",
                      "DELETE FROM mobster_operator_audit",
                      "SELECT * FROM mobster_rights_claim",
                      "SELECT mobster_status_push_enqueue(NULL,NULL,NULL)",
                      "CREATE TABLE portable_forbidden(id int)"):
            try:
                with db.transaction():
                    db.execute(query)
            except InsufficientPrivilege:
                pass
            else:
                raise AssertionError("runtime incorrectly has operator/DDL privilege")
    with connect(RUNTIME, database) as listener:
        listener.autocommit = True
        listener.execute("LISTEN portable_fixture")
        with connect(RUNTIME, database) as sender:
            sender.execute("SELECT pg_notify('portable_fixture','synthetic')")
        notices = list(listener.notifies(timeout=5, stop_after=1))
        assert len(notices) == 1 and notices[0].payload == "synthetic"
    print(f"PostgreSQL 18 restricted role, privacy, Unicode tags and LISTEN passed: {database}")

def main():
    assert os.environ.get("MOBSTER_PORTABLE_REHEARSAL") == "synthetic-ci-only"
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("seed", "restore"))
    action = parser.parse_args().action
    validate_runtime_dsn("postgresql://mobster_runtime:fixture@postgres:5432/mobster")
    for bad in ("postgresql://mobster_runtime:fixture@neon.example/mobster",
                "postgresql://postgres:fixture@postgres/mobster",
                "postgresql://mobster_runtime:fixture@postgres/mobster?hostaddr=127.0.0.1"):
        try:
            validate_runtime_dsn(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid target allowed")
    verify("mobster" if action == "seed" else "mobster_rehearsal_restore", action == "seed")

if __name__ == "__main__":
    main()
