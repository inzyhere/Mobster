"""Run the real migration and social-event trigger assertions on disposable PostgreSQL."""
import os
from pathlib import Path
import unittest
import uuid

from backend.mobster.migrations import apply_migrations


@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class SocialActivityPostgres(unittest.TestCase):
    def test_rich_activity_contract(self):
        import psycopg
        from psycopg import sql
        schema = sql.Identifier("social_activity_" + uuid.uuid4().hex)
        with psycopg.connect(os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"]) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            db.execute(sql.SQL("SET search_path TO {}").format(schema))
            db.commit()
            try:
                apply_migrations(db)
                db.execute((Path(__file__).parent / "sql/rich_social_activity.sql").read_text())
            finally:
                db.rollback()
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
                db.commit()
