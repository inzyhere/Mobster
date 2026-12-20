"""Offline contention and recrawl check. Never use a service DSN or publisher.

Run with python -m backend.tests.search_frontier_smoke. The observation
delay is artificial. Reported rates describe only this local test.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import json
from multiprocessing import get_context
import tempfile
import time

import psycopg

from backend.mobster.db_pool import DatabaseConnector
from backend.mobster.migrations import apply_migrations, migration_status
from backend.mobster.video_crawl_runner import register
from backend.mobster.video_frontier import claim, enqueue, finish, run_one
from backend.mobster.video_watch import Observation
from backend.tests.native_postgres import NativePostgres


def _drain(dsn, revisit):
    """Each process owns one pool and three independent claim loops."""
    connect = DatabaseConnector(dsn, psycopg.connect, enabled=True, max_size=3)

    def worker():
        events = []

        def observe(url, origin):
            start = time.monotonic_ns()
            time.sleep(.005)
            events.append((start, time.monotonic_ns(), origin, url))
            slot = int(url.rsplit('/', 1)[1])
            if revisit and slot % 4 == 0:
                return None, 0
            # The final slot sorts last at each origin. An earlier error
            # would correctly defer the rest of that host for two minutes.
            if revisit and slot == 31:
                raise ValueError('inconclusive test observation')
            changed = ' changed' if revisit and slot % 4 == 2 else ''
            return Observation('Ocean currents ' + str(slot) + changed,
                               origin + '/cover.jpg', 180, None, (), None), 0

        for _ in range(4096):
            if not run_one(connect, observe):
                break
        return events

    try:
        with ThreadPoolExecutor(max_workers=3) as workers:
            batches = [workers.submit(worker) for _ in range(3)]
            return [e for batch in batches for e in batch.result()]
    finally:
        connect.close()


def _wave(pg, urls, revisit):
    start = time.monotonic()
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context('spawn')) as processes:
        runs = [processes.submit(_drain, pg.get_uri(), revisit) for _ in range(4)]
        batches = [future.result(timeout=180) for future in runs]
    seconds = time.monotonic() - start
    events = sorted(e for batch in batches for e in batch)
    if Counter(event[3] for event in events) != Counter(urls):
        raise AssertionError('missing or duplicate observation')
    last_end = {}
    for begin, end, origin, _ in events:
        if begin < last_end.get(origin, 0):
            raise AssertionError('overlapping observations for one origin')
        last_end[origin] = end
    return dict(revisit=revisit, observed=len(events), origins=len(last_end),
                per_batch=list(map(len, batches)), seconds=round(seconds, 3),
                observations_per_second=round(len(events) / seconds, 2))


def main():
    origins = [f'https://node{i}.example.org' for i in range(96)]
    urls = [f'{origin}/watch/{slot:02}' for origin in origins for slot in range(32)]
    with tempfile.TemporaryDirectory(prefix='frontier-smoke-') as directory:
        pg = NativePostgres(directory, locale_name='C.UTF-8')
        try:
            with psycopg.connect(pg.get_uri()) as db:
                apply_migrations(db)
                if not migration_status(db)['ready']:
                    raise AssertionError('incomplete disposable schema')
                for origin in origins:
                    register(db, origin, watch=True)
                for i in range(0, len(urls), 24):
                    if enqueue(db, urls[i:i+24], 1) != 24:
                        raise AssertionError('incomplete queue')
            with psycopg.connect(pg.get_uri()) as db:
                abandoned = claim(db)
            with psycopg.connect(pg.get_uri()) as db:
                # Simulate an expired worker on this disposable cluster.
                db.execute("""UPDATE mobster_video_watch_job
                    SET lease_until=now()-interval '1 minute' WHERE lease_id=%s""", (abandoned[-1],))
                db.execute('UPDATE mobster_video_crawl_source SET watch_after=now() WHERE origin=%s',
                           (abandoned[1],))
            for revisit in (False, True):
                with psycopg.connect(pg.get_uri()) as db:
                    if revisit:
                        db.execute('UPDATE mobster_video_watch_job SET due=now()')
                    db.execute('ANALYZE mobster_video_watch_job')
                report = _wave(pg, urls, revisit)
                with psycopg.connect(pg.get_uri()) as db:
                    if finish(db, abandoned, None, 0):
                        raise AssertionError('stale completion applied')
                    actual = {(outcome, int(hours)): count for outcome, hours, count in db.execute("""
                        SELECT outcome, round(extract(epoch FROM (due-now()))/3600), count(*)
                        FROM mobster_video_watch_job WHERE lease_id IS NULL GROUP BY 1,2""")}
                    expected = ({('review', 6):768, ('review', 24):1440,
                                 ('withdrawn', 168):768, ('retry', 0):96}
                                if revisit else {('review', 24):len(urls)})
                    if actual != expected:
                        raise AssertionError(f'wrong revisit distribution {actual}')
                    visible = db.execute("""SELECT count(*), count(DISTINCT domain),
                        count(*) FILTER (WHERE title LIKE '% changed')
                        FROM mobster_public_video_search_document""").fetchone()
                    if visible != ((2304, 96, 768) if revisit else (3072, 96, 0)):
                        raise AssertionError(f'wrong public projection {visible}')
                    if db.execute('SELECT 1 FROM mobster_general_video_search_document LIMIT 1').fetchone():
                        raise AssertionError('unexpected general admission')
                print(json.dumps(dict(report, public=visible[0], changed=visible[2],
                                      live_network=False)), flush=True)
        finally:
            pg.cleanup()


if __name__ == '__main__':
    main()
