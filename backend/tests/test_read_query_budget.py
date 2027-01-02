import os
import unittest
from unittest.mock import MagicMock

from backend.mobster.read_query_budget import apply_read_query_budget, STATEMENT_MS, LOCK_MS

ENABLED = {"MOBSTER_READ_QUERY_BUDGET_ENABLED": "true"}
DSN = os.environ.get("MOBSTER_AUTH_TEST_DATABASE_URL")


class ReadQueryBudgetTests(unittest.TestCase):
    def test_default_off_and_restricted_routes_only(self):
        conn = MagicMock()
        self.assertFalse(apply_read_query_budget(conn, "/topics", "GET", {}))
        for path, method in [("/feed", "POST"), ("/me/profile", "GET"), ("/auth/accounts", "POST"),
                             ("/catalogue/assets/example/download-url", "GET")]:
            self.assertFalse(apply_read_query_budget(conn, path, method, ENABLED))
        conn.cursor.assert_not_called()
        self.assertTrue(apply_read_query_budget(conn, "/feed", "GET", ENABLED))
        cur = conn.cursor.return_value.__enter__.return_value
        self.assertEqual(cur.execute.call_args.args[1], (f"{STATEMENT_MS}ms", f"{LOCK_MS}ms"))
        self.assertIn("true)", cur.execute.call_args.args[0])


@unittest.skipUnless(DSN, "requires disposable PostgreSQL CI database")
class ReadQueryBudgetPostgresTests(unittest.TestCase):
    def connect(self):
        import psycopg
        from psycopg.conninfo import conninfo_to_dict
        options = conninfo_to_dict(DSN)
        if not options.get("host", "").startswith("/") or not options.get("dbname", "").startswith("auth_"):
            raise RuntimeError("read budget test requires isolated local auth database")
        return psycopg.connect(DSN)

    def test_statement_timeout_rolls_back_and_does_not_leak(self):
        import psycopg
        with self.connect() as db:
            default_statement = db.execute("SHOW statement_timeout").fetchone()[0]
            default_lock = db.execute("SHOW lock_timeout").fetchone()[0]
            db.rollback()
            with self.assertRaises(psycopg.errors.QueryCanceled):
                with db.transaction():
                    apply_read_query_budget(db, "/topics", "GET", ENABLED)
                    self.assertEqual(db.execute("SELECT setting FROM pg_settings WHERE name = 'statement_timeout'").fetchone()[0], str(STATEMENT_MS))
                    db.execute("SELECT pg_sleep(3.1)")
            self.assertEqual(db.execute("SHOW statement_timeout").fetchone()[0], default_statement)
            self.assertEqual(db.execute("SHOW lock_timeout").fetchone()[0], default_lock)

    def test_lock_timeout_is_real_and_transaction_local(self):
        import psycopg
        import secrets
        key = secrets.randbits(50)
        with self.connect() as blocker, self.connect() as contender:
            blocker.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            with self.assertRaises(psycopg.errors.LockNotAvailable):
                with contender.transaction():
                    apply_read_query_budget(contender, "/feed", "GET", ENABLED)
                    self.assertEqual(contender.execute("SELECT setting FROM pg_settings WHERE name = 'lock_timeout'").fetchone()[0], str(LOCK_MS))
                    contender.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            blocker.rollback()
            self.assertEqual(contender.execute("SELECT 1").fetchone(), (1,))
