"""Operator feature activation defaults and privilege separation.

Real database tests permit only a disposable local PostgreSQL database and
create a randomly named schema and independent synthetic login.
"""
from contextlib import nullcontext
import os
from pathlib import Path
import unittest
from unittest.mock import Mock
import uuid

from backend.mobster.feature_activation import FEATURES, active, activation_snapshot


class ActivationUnitTests(unittest.TestCase):
    def test_missing_database_fails_closed_without_cache(self):
        c = Mock()
        c.connection.transaction.return_value = nullcontext()
        c.fetchall.return_value = [(feature, feature == "dm") for feature in FEATURES]
        self.assertTrue(active(c, "dm"))
        self.assertFalse(active(c, "live"))
        self.assertFalse(active(c, "unknown"))
        c.execute.side_effect = OSError("disconnected")
        self.assertEqual(activation_snapshot(c), dict.fromkeys(FEATURES, False))

    def test_missing_unsafe_or_malformed_rows_fail_closed(self):
        c = Mock()
        c.connection.transaction.return_value = nullcontext()
        for rows in ([], [("dm", True)], [("dm", True)] * len(FEATURES)):
            c.fetchall.return_value = rows
            self.assertFalse(active(c, "dm"))
        c.fetchall.return_value = [(feature, "truthy") for feature in FEATURES]
        self.assertFalse(any(activation_snapshot(c).values()))


DSN = os.getenv("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "requires isolated disposable PostgreSQL")
class ActivationPostgresTests(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict

        options = conninfo_to_dict(DSN)
        host = options.get("host", "")
        assert options.get("dbname", "").startswith("ephemeral_") and host.startswith("/") and os.path.isdir(host)
        assert "," not in host and not options.get("hostaddr") and not options.get("service")
        assert DSN not in (os.getenv("DATABASE_URL"), os.getenv("MOBSTER_DATABASE_URL"))
        self.schema = "activation_" + uuid.uuid4().hex
        self.role = "activation_runtime_" + uuid.uuid4().hex
        self.password = uuid.uuid4().hex + uuid.uuid4().hex
        self.owner = psycopg.connect(DSN, options="-c search_path=" + self.schema + ",public")
        self.addCleanup(self.owner.close)
        self.addCleanup(self.clean)
        with self.owner.transaction():
            self.owner.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
            self.owner.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEROLE NOBYPASSRLS PASSWORD {}")
                               .format(sql.Identifier(self.role), sql.Literal(self.password)))
            # Simulate an unsafe default grant. Migration must revoke it.
            self.owner.execute(sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT ALL ON TABLES TO {}")
                               .format(sql.Identifier(self.schema), sql.Identifier(self.role)))
            self.owner.execute(Path(__file__).resolve().parents[1].joinpath(
                "migrations/119_operator_feature_activation.sql").read_text())
            # Isolate only the feature gate portion of 124; it appears before
            # factor tables, which are tested separately against all migrations.
            gate=Path(__file__).resolve().parents[1].joinpath(
                "migrations/124_consumer_factor_enrollment.sql").read_text().split(
                    "ALTER TABLE mobster_factor_challenge",1)[0]
            self.owner.execute(gate)
            self.owner.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                sql.Identifier(self.schema), sql.Identifier(self.role)))
            self.owner.execute(sql.SQL("GRANT SELECT ON mobster_feature_activation TO {}").format(sql.Identifier(self.role)))

    def clean(self):
        import psycopg
        from psycopg import sql
        self.owner.rollback()
        with psycopg.connect(DSN) as db:
            db.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(self.schema)))
            db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(self.role)))

    def runtime(self):
        import psycopg
        # Authenticate with the actual restricted login, not SET ROLE on an
        # administrator session. Disposable server must permit local login.
        return psycopg.connect(DSN, user=self.role, password=self.password,
                               options="-c search_path=" + self.schema + ",public")

    def test_operator_can_activate_runtime_cannot_mutate(self):
        import psycopg
        with self.runtime() as db, db.cursor() as c:
            self.assertEqual(activation_snapshot(c), dict.fromkeys(FEATURES, False))
        with self.owner.transaction():
            self.owner.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='synthetic-verification' WHERE feature='dm'")
            # Admin credentials cannot be treated as a runtime reader.
            self.assertFalse(active(self.owner.cursor(), "dm"))
        with self.runtime() as db, db.cursor() as c:
            self.assertTrue(active(c, "dm"))
            self.assertFalse(active(c, "stories"))
            for statement in (
                "UPDATE mobster_feature_activation SET enabled=true",
                "DELETE FROM mobster_feature_activation",
                "TRUNCATE mobster_feature_activation",
                "INSERT INTO mobster_feature_activation(feature) VALUES('test')",
                "ALTER TABLE mobster_feature_activation ADD COLUMN fake text",
            ):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege), db.transaction():
                    c.execute(statement)
            self.assertTrue(active(c, "dm"))

    def test_overprivileged_runtime_and_missing_relation_fail_closed(self):
        from psycopg import sql
        with self.owner.transaction():
            self.owner.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='fixture' WHERE feature='dm'")
            self.owner.execute(sql.SQL("GRANT UPDATE(enabled) ON mobster_feature_activation TO {}").format(sql.Identifier(self.role)))
        with self.runtime() as db, db.cursor() as c:
            self.assertFalse(active(c, "dm"))
        with self.owner.transaction():
            self.owner.execute("ALTER TABLE mobster_feature_activation RENAME TO hidden_activation")
        with self.runtime() as db, db.cursor() as c:
            c.execute("SELECT 1")
            self.assertEqual(c.fetchone()[0], 1)
            self.assertFalse(active(c, "dm"))
            c.execute("SELECT 2")
            self.assertEqual(c.fetchone()[0], 2)

    def test_admin_set_role_is_not_an_independent_runtime_login(self):
        from psycopg import sql
        with self.owner.transaction():
            self.owner.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='fixture' WHERE feature='dm'")
            self.owner.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self.role)))
            self.assertFalse(active(self.owner.cursor(), "dm"))
