"""Opt-in transaction-local latency limits for selected read-dominated routes.

Never changes migration, upload worker, administrative or global pool limits.
PostgreSQL handles cancellation/rollback; this is a statement/lock budget,
not a deceptive total HTTP deadline.
"""
import os

ROUTES = frozenset(("/topics", "/feed"))
STATEMENT_MS = 2500
LOCK_MS = 500


def apply_read_query_budget(connection, path, method, environ=None):
    env = os.environ if environ is None else environ
    if (env.get("MOBSTER_READ_QUERY_BUDGET_ENABLED", "").strip().lower() != "true"
            or method != "GET" or path not in ROUTES):
        return False
    with connection.cursor() as cur:
        cur.execute("SELECT set_config('statement_timeout',%s,true), "
                    "set_config('lock_timeout',%s,true)",
                    (f"{STATEMENT_MS}ms", f"{LOCK_MS}ms"))
    return True
