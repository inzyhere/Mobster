"""Disposable local PostgreSQL compatibility check for migration 107."""
import json
import os
import unittest
import uuid
from pathlib import Path

DSN=os.getenv("MOBSTER_EXPRESSION_TEST_DATABASE_URL")
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(DSN,"requires disposable PostgreSQL")
class ExpressionMigrationPostgresTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.psycopg=psycopg
        self.schema="test_expression_"+uuid.uuid4().hex
        self.db=psycopg.connect(DSN)
        self.db.execute(f'CREATE SCHEMA "{self.schema}"')
        self.db.execute(f'SET search_path TO "{self.schema}"')
        self.db.execute("CREATE TABLE mobster_post_comment (external_gif_provider TEXT, external_gif_key TEXT, state TEXT NOT NULL)")
        self.db.execute((ROOT/"migrations/098_comment_gif_delivery_references.sql").read_text())
        self.base={"url":"https://static.klipy.com/test.gif","previewUrl":"https://static.klipy.com/test.webp","title":"Test","attribution":""}
        self.db.execute("INSERT INTO mobster_post_comment VALUES ('klipy','existing','approved',%s::jsonb)",(json.dumps(self.base),))
        self.db.commit()
        self.db.execute((ROOT/"migrations/107_comment_expression_media.sql").read_text())
        self.db.commit()

    def tearDown(self):
        self.db.rollback()
        self.db.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        self.db.commit()
        self.db.close()

    def test_existing_gif_and_new_kinds_coexist(self):
        stored=self.db.execute("SELECT external_gif_delivery FROM mobster_post_comment WHERE external_gif_key='existing'").fetchone()[0]
        self.assertEqual(stored,self.base)
        for kind in ("sticker","static-meme","clip"):
            new=dict(self.base,kind=kind)
            if kind=="clip": new["clipUrl"]="https://static.klipy.com/test.mp4"
            self.db.execute("INSERT INTO mobster_post_comment VALUES ('klipy',%s,'pending',%s::jsonb)",(kind,json.dumps(new)))
        self.db.commit()
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_post_comment").fetchone()[0],4)
        self.db.commit()
        for bad in (dict(self.base,kind="clip"),dict(self.base,kind="wrong"),
                    dict(self.base,kind="sticker",clipUrl="https://static.klipy.com/test.mp4")):
            with self.assertRaises(self.psycopg.errors.CheckViolation):
                self.db.execute("INSERT INTO mobster_post_comment VALUES ('klipy','bad','pending',%s::jsonb)",(json.dumps(bad),))
            self.db.rollback()
