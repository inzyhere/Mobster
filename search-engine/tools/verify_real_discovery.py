"""Exercise actual search requests against an empty disposable database.

No production connection, seeded video records, paid API calls, or mock provider
results. Uses the production SearchGateway, Discovery and maintenance worker.
Requires native PostgreSQL and psycopg. Results remain source-page metadata.
"""
import argparse
from collections import Counter
from dataclasses import dataclass, replace
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.tests.native_postgres import NativePostgres, native_available
from backend.mobster.migrations import apply_migrations, migration_status
from backend.mobster.video_demand import Discovery, normalize_demand
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_discovery_providers import WebShortlist, providers, crawlable_hint
from backend.mobster.video_crawl_runner import open_web_target
from backend.mobster.video_index import search_index
from backend.mobster.video_discovery_urls import metadata_only_origin, watch_target
from backend.mobster.video_watch import landing_target
from backend.mobster.video_search import rank
from backend.mobster.video_search_evaluation import score
import psycopg

QUERIES = ("ocean currents", "python tutorials", "classical music", "cricket",
           "shah rukh khan")


def web_yield(hints, jobs, public, cold, delayed):
    """Exact URL overlap across one empty-index run. Emit counts only.

    A queued URL can also have been found by a link on another page.
    Overlap cannot identify which provider or page caused a discovery.
    """
    groups = {kind:set() for kind in ('metadata', 'direct', 'opaque', 'landing')}
    for url in hints:
        if metadata_only_origin(url):
            kind = 'metadata'
        elif watch_target(url):
            kind = 'direct'
        else:
            kind = 'landing' if landing_target(url) else 'opaque'
        groups[kind].add(url)
    # Keep independent child links and other new jobs visible even when
    # their URLs were absent from every input. Do not credit them to a hint.
    groups['outside_inputs'] = (jobs | public | cold | delayed) - hints
    return {kind:dict(urls=len(urls), queued=len(urls & jobs), public=len(urls & public),
                      by_25s=len(urls & cold), delayed=len(urls & delayed))
            for kind,urls in groups.items()}


def pending_slots(db, fingerprint):
    """Read this demand's remaining links just after its last timed response."""
    return dict(db.execute("""SELECT j.watch_url, CASE
            WHEN NOT s.enabled OR NOT s.watch_allowed THEN 'disabled'
            WHEN j.lease_until>statement_timestamp() THEN 'in_flight'
            WHEN j.due>statement_timestamp() THEN 'job_wait'
            WHEN greatest(s.watch_after,s.lease_until)>statement_timestamp() THEN 'publisher_wait'
            ELSE 'ready' END
        FROM mobster_video_validation v
        JOIN mobster_video_demand d USING(fingerprint)
        JOIN mobster_video_watch_job j USING(watch_url)
        JOIN mobster_video_crawl_source s USING(origin)
        WHERE v.fingerprint=%s AND d.expires_at>statement_timestamp()""", (fingerprint,)))


def delayed_slots(slots, results):
    """Exact URL intersection only. A missing link may have committed between reads."""
    return dict(Counter(slots.get(url, 'not_pending') for url in {r['url'] for r in results}))


def warm_workload(checks, probes, previous=None):
    """Replay each submission against its own cold response, then only new probes."""
    seen = {normalize_demand(previous)} if previous else set()
    for check in checks:
        seen.add(normalize_demand(check['query']))
        yield check['query'], check
    for query in probes:
        key = normalize_demand(query)
        if key not in seen:
            seen.add(key)
            yield query, None


def probe_reuse(probes, hints, delivered):
    """Count distinct held-out requests and URLs on the frozen, unseeded index."""
    hits = set().union(*probes)
    return dict(queries=len(probes), nonempty=sum(map(bool,probes)),
                urls=len(hits), outside_inputs=len(hits - hints), previously_served=len(hits & delivered))


@dataclass
class ColdMeasurement:
    response: dict
    first_response: dict
    first_seconds: float
    hit_seconds: float | None
    first_ids: set
    polls: int = 0
    late_count: int | None = None


def measure_cold(request, query, start, *, combined, clock=time.monotonic, sleeper=time.sleep):
    """Only responses completed within 25 seconds count toward the cold check."""
    first = request(query)
    elapsed = clock() - start
    if elapsed > 25:
        empty = dict(first, results=[], recheck_after_seconds=None)
        return ColdMeasurement(empty, empty, elapsed, None, set(), late_count=len(first['results']))
    ids = {r['video_id'] for r in first['results']}
    sample = ColdMeasurement(first, first, elapsed, elapsed if ids else None, ids)
    # A combined response can be served by a catalogue while independent
    # publisher validation continues. Keep watching within the same budget.
    while not sample.response['results'] or (combined and elapsed < 20):
        if sample.response.get('discovery') == 'limited' and not combined:
            break
        if clock() - start + 2 >= 25:
            break
        sleeper(2)
        if clock() - start >= 25:
            break
        response = request(query, refresh=True)
        sample.polls += 1
        elapsed = clock() - start
        if elapsed > 25:
            sample.late_count = len(response['results'])
            break
        sample.response = response
        if sample.hit_seconds is None and response['results']:
            sample.hit_seconds = elapsed
            sample.first_ids = {r['video_id'] for r in response['results']}
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--web-only', action='store_true',
                      help='Test anonymous general open-web search without video catalogues')
    mode.add_argument('--combined', action='store_true',
                      help='Test authorized web inputs and existing video catalogues together')
    parser.add_argument('--web-input',action='append',choices=('firecrawl','freeserp','searxng'),
                        help='Authorized anonymous discovery input; repeat for more than one')
    parser.add_argument('--query', action='append', help='Independent submitted query; repeat for workload')
    parser.add_argument('--previous-query', help='Submit once immediately before a single new query to test a quick topic change')
    parser.add_argument('--semantic-evaluation',action='store_true',
                        help='Test automatic embeddings with a provisioned local model on the disposable DB')
    parser.add_argument('--app-smoke',action='store_true',
                        help='Verify account-scoped /v1/search on the same post-discovery disposable DB')
    parser.add_argument('--probe-query',action='append',default=[],
                        help='Additional read-only warm query, never sent to discovery')
    parser.add_argument('--trace-refresh', action='store_true',
                        help='Compare queued jobs and public commits around a deferred read')
    parser.add_argument('--trace-publishers', action='store_true',
                        help='Report host-only claims and committed HTML observations')
    parser.add_argument('--trace-yield', action='store_true',
                        help='Count exact web hint, job and result URL overlap after discovery')
    parser.add_argument('--trace-slots', action='store_true',
                        help='Compare pending publisher slots with URLs in the deferred read')
    parser.add_argument('--video-paths', action='store_true',
                        help='Diagnose direct video URLs within one ordinary anonymous lookup')
    parser.add_argument('--drain-metadata-seconds', type=int, default=0,
                        choices=range(121), metavar='0..120',
                        help='Observe durable metadata retry after the cold-query window')
    args = parser.parse_args()
    if args.trace_yield and not args.web_only:
        parser.error('--trace-yield requires --web-only')
    if args.web_input and not (args.web_only or args.combined):
        parser.error('--web-input requires --web-only or --combined')
    if args.video_paths and (not args.web_only or 'firecrawl' not in (args.web_input or ['firecrawl'])):
        parser.error('--video-paths requires an independent Firecrawl web lookup')
    queries = tuple(args.query or QUERIES)
    if args.previous_query and (len(queries) != 1 or args.previous_query.casefold() == queries[0].casefold()):
        parser.error('--previous-query requires one different --query')
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.trace_publishers:
        logging.getLogger('backend.mobster.video_frontier.publisher').setLevel(logging.DEBUG)
    if not native_available():
        raise RuntimeError("native PostgreSQL is unavailable")
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("MOBSTER_DATABASE_URL", None)
    os.environ["MOBSTER_FREE_URL_DISCOVERY"] = ",".join(dict.fromkeys(
        args.web_input or ["firecrawl"])) if args.web_only or args.combined else ""
    os.environ["MOBSTER_WEB_STRICT_ADMISSION"] = "false"
    events = []
    lock = threading.Lock()
    input_urls, delayed_urls = set(), set()

    workload_start = None

    def instrument(provider):
        def lookup(query):
            start = time.monotonic()
            event = {"provider": provider.name, "query": query}
            if workload_start is not None:
                event["started_ms"] = round((start-workload_start)*1000)
            try:
                rows = provider.fetch(query)
                if args.trace_yield:
                    with lock:
                        input_urls.update(r['url'] for r in rows)
                        if isinstance(rows, WebShortlist):
                            input_urls.update(r['url'] for r in rows.alternatives)
                            event['same_page_alternatives'] = len(rows.alternatives)
                ranked = rank(query,[r for r in rows if not r.get("_landing_page_hint")])
                event.update(hints=len(rows), relevant_hints=len(ranked),
                             discovery_only_landings=sum(bool(r.get("_landing_page_hint")) for r in rows),
                             hint_domains=sorted({r['domain'] for r in rows}),
                             relevant_domains=sorted({r['domain'] for r in ranked}),
                             crawlable_hints=sum(open_web_target(r['url'], metadata_evidence=crawlable_hint(r)) for r in ranked))
                return rows
            except Exception as exc:
                event.update(error=type(exc).__name__)
                # Only known adapter constants. Never print a response
                # body, remote error message or request URL.
                if type(exc) is ValueError and str(exc) in {
                    'profile fallback','independent web index unavailable',
                    'oversized discovery response','invalid independent web response',
                    'invalid web discovery response','invalid discovery response'}:
                    event['adapter_reason']=str(exc)
                if isinstance(getattr(exc, "code", None), int):
                    event["http_status"] = exc.code
                raise
            finally:
                event["elapsed_ms"] = round((time.monotonic()-start)*1000)
                with lock:
                    events.append(event)
                print(json.dumps(event), flush=True)
        return replace(provider, lookup=lookup)

    sources = [instrument(p) for p in providers(video_paths=args.video_paths, public_index=True)
               if (p.web_hints and (args.web_only or args.combined)
                   or not p.web_hints and not args.web_only and p.name in ("sepia", "archive"))]

    def evidence_kind(url, endpoint):
        # Diagnostic categories from the actual persisted publisher evidence.
        # In combined mode these cannot establish which input found the URL.
        p = urlsplit(endpoint or '')
        if p.hostname == 'archive.org' and p.path.startswith('/metadata/'):
            return 'archive_api'
        if p.path.startswith('/api/v1/videos/'):
            return 'video_instance_api'
        if endpoint == url:
            return 'publisher_watch'
        return 'publisher_metadata_or_sitemap'
    def metadata_jobs(db):
        origins = [o for o, in db.execute('SELECT origin FROM mobster_video_crawl_source')
                   if metadata_only_origin(o)]
        if not origins:
            return []
        return [{'url':u,'outcome':status,'failures':failures,'wait_seconds':wait,'in_flight':active,
                 'priority':priority}
                for u,status,failures,wait,active,priority in db.execute("""SELECT j.watch_url,
                coalesce(j.outcome,'pending'),j.failures,
                greatest(0,extract(epoch FROM greatest(j.due,s.watch_after)-now()))::int,
                j.lease_id IS NOT NULL AND j.lease_until>now(),j.priority
                FROM mobster_video_watch_job j JOIN mobster_video_crawl_source s USING(origin)
                WHERE j.origin=ANY(%s) AND s.enabled AND s.watch_allowed
                ORDER BY j.due,j.watch_url LIMIT 128""",(origins,))]

    checks = []
    late_checks = []
    refresh_checks = []
    faults = []
    with tempfile.TemporaryDirectory(prefix="mobster-real-") as directory:
        pg = NativePostgres(directory, locale_name='C.UTF-8')
        service = None
        try:
            def connect():
                return psycopg.connect(pg.get_uri())

            with connect() as db:
                apply_migrations(db)
                if apply_migrations(db):
                    raise RuntimeError('migration replay was not idempotent')
                if not migration_status(db)["ready"]:
                    raise RuntimeError("disposable schema not ready")
                from backend.mobster.migrations import _migration_files, _migration_sql_and_checksums
                ledger = {v: sorted(_migration_sql_and_checksums(path)[2])
                          for v,path in _migration_files(Path(__file__).resolve().parents[2]/'backend/migrations')}
                print(json.dumps({'accepted_migration_checksums':ledger}),flush=True)
                print(json.dumps({'migration_filenames':[path.name for _,path in
                    _migration_files(Path(__file__).resolve().parents[2]/'backend/migrations')]}),flush=True)
                initial = db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone()[0]
                if initial != 0:
                    raise RuntimeError("expected empty index")
            semantic = None
            if args.semantic_evaluation:
                from verify_independent_search import install_disposable_semantic_schema
                from backend.mobster.video_semantic_search import configured
                semantic = configured()
                if not semantic:
                    raise RuntimeError('missing local semantic configuration')
                with connect() as db:
                    install_disposable_semantic_schema(db)
                started = time.monotonic()
                semantic[0].encode(['model warmup'],query=True)
                print(json.dumps({'local_model_load_ms':round((time.monotonic()-started)*1000),
                                  'experimental_threshold':semantic[1]}),flush=True)
            secret = os.urandom(32)
            service = Discovery(connect, secret, sources, public_index=True,semantic=semantic)
            gateway = SearchGateway(None, enabled=True, public_index=True, rust_enabled=False,
                                    index_connection_factory=connect, cursor_secret=secret,
                                    discovery=service, live_wait=True,semantic=semantic)

            def request(query,api=gateway,*,refresh=False):
                status = []
                params = {'q':query,'limit':10}
                if refresh:
                    params['kind']='refresh'
                body = api(dict(PATH_INFO='/search', REQUEST_METHOD='GET',
                                    QUERY_STRING=urlencode(params)),
                               lambda code, headers: status.append(code))
                if status != ['200 OK']:
                    raise RuntimeError('search gateway failed: '+str(status))
                value = json.loads(b''.join(body))
                if not isinstance(value.get('results'), list):
                    raise RuntimeError('invalid search response')
                # Reuse the evaluator on actual API rows. Missing judgments
                # remain unknown. Never infer relevance from a nonempty list.
                metrics=score(query,value['results'],{})
                for name in ('invalid_count','duplicate_count','document_count','wrong_episode_count'):
                    if metrics[name]:
                        faults.append((query,name,metrics[name]))
                return value

            workload_start=time.monotonic()
            if args.previous_query:
                previous=request(args.previous_query)
                print(json.dumps({'abandoned_query':args.previous_query,
                    'first_response_results':len(previous['results']),
                    'elapsed_ms':round((time.monotonic()-workload_start)*1000)}),flush=True)
            for index, query in enumerate(queries):
                with connect() as db:
                    before, _ = search_index(db, query, 0, 10, public_index=True)
                    before_total = db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone()[0]
                    before_urls = {u for u, in db.execute("SELECT watch_url FROM mobster_public_video_search_document")}
                start = time.monotonic()
                if args.previous_query:
                    print(json.dumps({'new_submission_ms':round((start-workload_start)*1000)}),flush=True)
                sample = measure_cold(request, query, start, combined=args.combined)
                first, result = sample.first_response, sample.response
                first_elapsed, first_hit = sample.first_seconds, sample.hit_seconds
                first_hit_ids = sample.first_ids
                with connect() as db:
                    if args.trace_slots:
                        slots = pending_slots(db, service._fingerprint(normalize_demand(query)))
                    indexed = db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone()[0]
                    visible = db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone()[0]
                    origins = db.execute("SELECT count(*) FROM mobster_video_crawl_source").fetchone()[0]
                    jobs = db.execute("SELECT count(*) FROM mobster_video_watch_job").fetchone()[0]
                    hints = db.execute("SELECT count(*) FROM mobster_video_watch_job WHERE hint_terms IS NOT NULL").fetchone()[0]
                    domains = db.execute("SELECT count(DISTINCT domain) FROM mobster_public_video_search_document").fetchone()[0]
                    outcomes = dict(db.execute("SELECT coalesce(outcome,'pending'),count(*) FROM mobster_video_watch_job GROUP BY 1").fetchall())
                    evidence = [{"url":u,"title":t,"domain":d,"evidence":evidence_kind(u,e)}
                                for u,t,d,e in db.execute("""SELECT watch_url,title,domain,publisher_sitemap
                                FROM mobster_video_search_document WHERE watch_url IN
                                (SELECT watch_url FROM mobster_public_video_search_document)
                                ORDER BY watch_url""") if u not in before_urls]
                    metadata = metadata_jobs(db)
                    result_urls = {item['url'] for item in result['results']}
                    new_served_evidence = [r for r in evidence if r['url'] in result_urls]
                check = {"query":query,"initial_results":len(rank(query,before)),
                         "first_response_results":len(first['results']),
                         "first_response_ms":round(first_elapsed*1000),
                         "first_hit_ms":round(first_hit*1000) if first_hit is not None else None,
                         "first_hits_still_visible":len(first_hit_ids.intersection(
                             r['video_id'] for r in result['results'])),
                         "first_discovery":first.get('discovery'),"discovery":result.get('discovery'),
                         "polls":sample.polls,"excluded_late_results":sample.late_count,
                         "indexed_total":indexed,"public_visible_total":visible,
                         "public_visible_before":before_total,"automatic_origins":origins,
                         "durable_watch_jobs":jobs,"topic_hints":hints,"public_domains":domains,"watch_outcomes":outcomes,
                         "metadata_jobs":metadata[:30],"metadata_job_count":len(metadata),
                         "new_public_evidence":evidence[:30],"new_public_evidence_count":len(evidence),
                         "new_served_evidence":new_served_evidence,"results":[
                             {"title":item["title"],"url":item["url"],"tier":item.get("relevance_tier")} for item in result['results']],
                         "result_domains": sorted({item["domain"] for item in result["results"]}),
                         "elapsed_ms":round((time.monotonic()-start)*1000)}
                if args.trace_slots:
                    check['pending_after_read'] = dict(Counter(slots.values()))
                checks.append(check)
                print(json.dumps(check,ensure_ascii=False),flush=True)
                # Keep the original cold score and observe the separate
                # one-shot follow-up the Android client can make. Count
                # this wait toward the existing inter-query minimum.
                gap=max(p.interval for p in sources)+0.1 if index+1 < len(queries) and sources else 0
                next_submit=time.monotonic()+gap
                delay=result.get('recheck_after_seconds')
                if (not result['results'] and not result.get('has_more')
                        and result.get('discovery') in ('discovering','partial')
                        and type(delay) is int and 10 <= delay <= 95):
                    time.sleep(delay)
                    refreshed=request(query,refresh=True)
                    observed={'query':query,'wait_seconds':delay,
                              'elapsed_ms':round((time.monotonic()-start)*1000),
                              'titles':[r['title'] for r in refreshed['results']]}
                    if args.trace_yield:
                        delayed_urls.update(r['url'] for r in refreshed['results'])
                    if args.trace_slots:
                        observed['prior_slots'] = delayed_slots(slots, refreshed['results'])
                    if args.trace_refresh:
                        # Observe the disposable index after timing the API read.
                        # Never wake a worker or count these rows as served.
                        pending = {j['url']:j['priority'] for j in metadata if j['outcome']=='pending'}
                        with connect() as db:
                            observed['committed_since_poll'] = [
                                {'title':title,'prior_priority':pending[url]}
                                for url,title in db.execute('''SELECT watch_url,title
                                    FROM mobster_public_video_search_document
                                    WHERE watch_url=ANY(%s) ORDER BY watch_url LIMIT 8''',
                                    (list(pending),))]
                    refresh_checks.append(observed)
                    print(json.dumps({'deferred_read':observed},ensure_ascii=False),flush=True)
                time.sleep(max(0,next_submit-time.monotonic()))
            # Observe the real scheduled worker without advancing its clock,
            # renewing demand or forcing a wake. Keep immediate coverage separate.
            if args.drain_metadata_seconds:
                with connect() as db:
                    pending = metadata_jobs(db)
                eligible = {j['url']:(j['outcome'],j['failures']) for j in pending
                            if j['outcome'] in ('pending','retry') and
                            (j['in_flight'] or j['wait_seconds'] <= args.drain_metadata_seconds)}
                deadline = time.monotonic()+args.drain_metadata_seconds
                print(json.dumps({'metadata_drain_initial':pending,'eligible':len(eligible)}),flush=True)
                while eligible and time.monotonic() < deadline:
                    time.sleep(min(2, max(0, deadline-time.monotonic())))
                    with connect() as db:
                        remaining = metadata_jobs(db)
                    if any(j['url'] in eligible and (j['outcome'],j['failures']) != eligible[j['url']]
                           for j in remaining):
                        break
                with connect() as db:
                    after = metadata_jobs(db)
                with connect() as db:
                    confirmed = db.execute("""SELECT domain,title FROM mobster_public_video_search_document
                        ORDER BY domain,title LIMIT 40""").fetchall()
                print(json.dumps({'metadata_drain_final':after,'verified_public_titles':confirmed},
                                 ensure_ascii=False),flush=True)
                read_only = SearchGateway(None,enabled=True,public_index=True,rust_enabled=False,
                                          index_connection_factory=connect,cursor_secret=secret,
                                          discovery=None,live_wait=False)
                for query in queries:
                    result = request(query,read_only)
                    late = {'query':query,'results':[{'title':i['title'],'url':i['url']} for i in result['results']],
                            'result_domains':sorted({i['domain'] for i in result['results']})}
                    late_checks.append(late)
                    print(json.dumps({'late_gateway_query':late},ensure_ascii=False),flush=True)
            if args.probe_query or semantic or args.app_smoke or args.trace_yield:
                # No provider calls or backfill in this phase. Close workers
                # before comparing retrieval modes on the same committed data.
                service.close()
                service = None
                if args.trace_yield:
                    with connect() as db:
                        db.execute("SET TRANSACTION READ ONLY")
                        jobs = {u for u, in db.execute("SELECT watch_url FROM mobster_video_watch_job")}
                        public = {u for u, in db.execute("SELECT watch_url FROM mobster_public_video_search_document")}
                    cold_urls = {r['url'] for c in checks for r in c['results']}
                    print(json.dumps({'web_url_overlap':web_yield(
                        input_urls, jobs, public, cold_urls, delayed_urls)}), flush=True)
                with connect() as db:
                    committed = db.execute("""SELECT domain,title FROM mobster_public_video_search_document
                         ORDER BY domain,title LIMIT 40""").fetchall()
                print(json.dumps({'committed_public_titles':committed},ensure_ascii=False),flush=True)
                if semantic:
                    with connect() as db:
                        current,visible=db.execute("""SELECT count(v.canonical_key),count(*)
                            FROM mobster_public_video_search_document d
                            LEFT JOIN mobster_video_semantic_v1 v
                              ON d.canonical_key=v.canonical_key AND v.source_title=d.title
                              AND v.source_description IS NOT DISTINCT FROM d.video_description
                              AND v.model_id=%s""",(semantic[0].model_id,)).fetchone()
                    print(json.dumps({'auto_embeddings':current,'public_videos':visible}),flush=True)
                    if visible and not current:
                        raise RuntimeError('worker did not automatically index any embeddings')
                for mode,config in [('lexical',None),('combined',semantic)]:
                    if mode=='combined' and config is None:
                        continue
                    reader=SearchGateway(None,enabled=True,public_index=True,rust_enabled=False,
                        index_connection_factory=connect,cursor_secret=secret,semantic=config)
                    retained=0
                    warm_nonempty=0
                    warm_domains=set()
                    probes=[]
                    for query,original in warm_workload(checks,args.probe_query,args.previous_query):
                        started=time.monotonic()
                        response=request(query,reader)
                        latency=round((time.monotonic()-started)*1000)
                        if original is not None:
                            warm_nonempty += int(bool(response['results']))
                            warm_domains.update(item['domain'] for item in response['results'])
                            original_urls={entry['url'] for entry in original['results']}
                            retained+=int(any(r['url'] in original_urls for r in response['results']))
                        elif args.trace_yield:
                            probes.append({r['url'] for r in response['results']})
                        print(json.dumps({'warm_mode':mode,'probe':query,
                           'latency_ms':latency,
                           'partial':response.get('partial'),
                           'hits':[(r['title'],r['domain'],r['relevance_tier']) for r in response['results']]},
                           ensure_ascii=False),flush=True)
                    if args.trace_yield:
                        print(json.dumps({'mode':mode,'probe_reuse':probe_reuse(
                            probes, input_urls, cold_urls | delayed_urls)}),flush=True)
                    print(json.dumps({'mode':mode,'warm_queries_with_results':warm_nonempty,
                                      'warm_result_domains':sorted(warm_domains),
                                      'cold_queries_retaining_a_hit':retained,
                                      'cold_queries':len(queries)}),flush=True)
                if args.app_smoke:
                    from backend.tests.search_app_smoke import check_app
                    print(json.dumps(check_app(pg, queries)), flush=True)
        finally:
            if service is not None:
                service.close()
            pg.cleanup()
    all_returned = bool(checks) and all(c["results"] for c in checks)
    active_lookups=sum(event['query']==queries[0].casefold() for event in events)
    passed = all_returned and not faults and (not args.previous_query or active_lookups > 0)
    print(json.dumps({"queries_with_results": sum(bool(c["results"]) for c in checks),
                      "first_responses_with_results":sum(bool(c["first_response_results"]) for c in checks),
                      "deferred_reads":len(refresh_checks),
                      "deferred_reads_with_results":sum(bool(c['titles']) for c in refresh_checks),
                      "structural_faults":faults,"relevance_judged":False,
                      "quick_topic_change":bool(args.previous_query),
                      "followup_lookup_attempts":active_lookups if args.previous_query else None,
                      "queries": len(checks), "provider_calls": len(events),
                      "served_domains": sorted({d for c in checks for d in c["result_domains"]}),
                      "gateway_requests":True, "initial_index_records":0,
                      "late_queries_with_results":sum(bool(c["results"]) for c in late_checks),
                      "late_queries":len(late_checks),
                      "web_only":args.web_only, "combined":args.combined,
                      "video_path_diagnostic":args.video_paths,
                      "configured_discovery_inputs":[p.name for p in sources],
                      "all_queries_returned_results":all_returned, "release_passed":False,
                      "passed":passed}), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
