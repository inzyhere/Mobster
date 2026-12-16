"""Exercise real free provider discovery against an empty disposable database.

No production connection, seeded video records, paid API calls, or mock provider
results. Exercises demand dispatch, persistence, and index ranking, not WSGI
or the continuous maintenance worker. Requires native PostgreSQL and psycopg.
"""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.tests.native_postgres import NativePostgres, native_available
from backend.mobster.migrations import apply_migrations, migration_status
from backend.mobster.video_demand import Discovery
from backend.mobster.video_discovery_providers import Provider, providers
from backend.mobster.video_index import search_index
from backend.mobster.video_search import rank
import psycopg

QUERIES = ("ocean currents", "python tutorials", "classical music", "cricket",
           "shah rukh khan")


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if not native_available():
        raise RuntimeError("native PostgreSQL is unavailable")
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("MOBSTER_DATABASE_URL", None)
    os.environ["MOBSTER_FREE_URL_DISCOVERY"] = ""
    os.environ["MOBSTER_WEB_STRICT_ADMISSION"] = "false"
    events = []
    lock = threading.Lock()

    def instrument(provider):
        def lookup(query):
            start = time.monotonic()
            event = {"provider": provider.name, "query": query}
            try:
                rows = list(provider.lookup(query))
                event.update(hints=len(rows), relevant_hints=len(rank(query, rows)))
                return rows
            except Exception as exc:
                event.update(error=type(exc).__name__)
                if isinstance(getattr(exc, "code", None), int):
                    event["http_status"] = exc.code
                raise
            finally:
                event["elapsed_ms"] = round((time.monotonic()-start)*1000)
                with lock:
                    events.append(event)
                print(json.dumps(event), flush=True)
        return Provider(provider.name, lookup, provider.interval)

    sources = [instrument(p) for p in providers() if p.name in ("sepia", "archive")]
    checks = []
    with tempfile.TemporaryDirectory(prefix="mobster-real-") as directory:
        pg = NativePostgres(directory)
        service = None
        try:
            def connect():
                return psycopg.connect(pg.get_uri())

            with connect() as db:
                apply_migrations(db)
                if not migration_status(db)["ready"]:
                    raise RuntimeError("disposable schema not ready")
                initial = db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone()[0]
                if initial != 0:
                    raise RuntimeError("expected empty index")
            service = Discovery(connect, os.urandom(32), sources)
            for query in QUERIES:
                start = time.monotonic()
                with connect() as db:
                    before, _ = search_index(db, query, 0, 10, public_index=True)
                    state, ticket = service.consider(db, query, before)
                future = service.dispatch(ticket)
                outcome = future.result(timeout=180) if future is not None else state
                with connect() as db:
                    rows, _ = search_index(db, query, 0, 10, public_index=True)
                    matches = rank(query, rows)
                    indexed = db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone()[0]
                    visible = db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone()[0]
                check = {"query": query, "initial_results": len(rank(query, before)),
                         "discovery": outcome, "indexed_total": indexed,
                         "public_visible_total": visible, "results": [
                             {"title": item["title"], "url": item["url"]} for item in matches],
                         "elapsed_ms": round((time.monotonic()-start)*1000)}
                checks.append(check)
                print(json.dumps(check, ensure_ascii=False), flush=True)
                # Respect the shared free-provider minimum interval.
                time.sleep(max(p.interval for p in sources)+0.1)
        finally:
            if service is not None:
                service.workers.shutdown(wait=True, cancel_futures=True)
                service.network.shutdown(wait=True, cancel_futures=True)
                service.sitemaps.shutdown(wait=True, cancel_futures=True)
            pg.cleanup()
    passed = bool(checks) and all(c["results"] for c in checks)
    print(json.dumps({"queries_with_results": sum(bool(c["results"]) for c in checks),
                      "queries": len(checks), "provider_calls": len(events),
                      "passed": passed}, indent=2), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
