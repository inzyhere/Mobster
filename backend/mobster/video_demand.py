"""Small per-process dispatcher with cross-instance PostgreSQL coalescing.

Query text lives only for the bounded lookup; after a crash, a new request
can reclaim an expired lookup. Once discovered, watch jobs survive restarts.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed, wait
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import hmac
import logging
import os
import threading
import time
import unicodedata
import uuid

from .video_discovery_providers import Provider, crawlable_hint, lookup_phrase, providers, public_words
from .video_frontier import enqueue, enqueue_indexed, promote_discovery_hints, run_one
from .video_search import episode, identity, rank, row, tokens, _EPISODE, topic_query
from .video_watch import landing_target, target


def insufficient(query, results):
    ranked = rank(query, results)
    strong = [r for r in ranked if r['relevance_tier'] >= 60]
    if episode(query):
        return not any(r['relevance_tier'] >= 110 for r in strong)
    if len(strong) < 4 or len({r['domain'] for r in strong}) < 2:
        return True
    cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    for item in strong:
        try:
            if datetime.fromisoformat(item['published_at']) > cutoff:
                return False
        except (TypeError, ValueError, KeyError):
            pass
    return True


def discovery_candidates(query, rows, *, expand=False):
    """Separate crawl nomination from serving relevance.

    Search-index titles/snippets are hints and often omit intent terms.
    Keep strong candidates first, then a bounded one-per-other-publisher
    shortlist ordered by topic overlap. Actual publisher evidence and the
    unchanged serving ranker remain mandatory for returned videos.
    """
    video_hints = [hit for hit in rows if not hit.get('_landing_page_hint')]
    ranked = rank(query, video_hints)
    if not expand:
        return ranked
    from urllib.parse import urlsplit
    known = {identity(hit['url']) for hit in ranked}
    represented = {urlsplit(hit['url']).hostname.removeprefix('www.') for hit in ranked}
    topic = set(tokens(topic_query(query)))
    buckets = {}
    for hit in video_hints:
        url = hit['url']
        if (not target(url, metadata_evidence=crawlable_hint(hit))
                or identity(url) in known):
            continue
        host = urlsplit(url).hostname.removeprefix('www.')
        # The original hit has already passed the discovery URL policy.
        # Generic web landing pages may reveal actual videos via crawl links.
        score = len(topic.intersection(tokens(hit['title'])))
        previous = buckets.get(host)
        if previous is None or score > previous[0]:
            buckets[host] = (score, hit)
    # Try publishers not yet represented by the strong title matches first.
    # One additional candidate per publisher prevents a dominant source
    # from consuming the fallback budget even when every title is weak.
    ordered = sorted(buckets.items(), key=lambda item:
        (item[0] in represented, -item[1][0]))
    result = ranked + [hit for _, (_, hit) in ordered[:6]]
    # Documents are an additional, bounded discovery-only shortlist. They
    # never displace direct video evidence or enter strict screening.
    from .video_crawl_runner import open_web_target
    represented.update(urlsplit(hit['url']).hostname.removeprefix('www.') for hit in result)
    landings = {}
    for hit in rows:
        url = hit['url']
        if not hit.get('_landing_page_hint') or not landing_target(url) or not open_web_target(url,discovery_landing=True):
            continue
        host=urlsplit(url).hostname.removeprefix('www.')
        score=len(topic.intersection(tokens(hit['title'])))
        if host not in landings or score>landings[host][0]:
            landings[host]=(score,hit)
    selected=sorted(landings.items(),key=lambda item:(item[0] in represented,-item[1][0]))
    return result + [hit for _,(_,hit) in selected[:4]]


def reserve(db, provider):
    with db.cursor() as cur:
        cur.execute("""INSERT INTO mobster_video_provider_budget AS b(provider,next_at)
            VALUES (%s,now()+%s*interval '1 second')
            ON CONFLICT(provider) DO UPDATE SET next_at=excluded.next_at
            WHERE b.next_at<=now() RETURNING provider""", (provider.name, provider.interval))
        return bool(cur.fetchone())


def verify_public_endpoints(connect, urls, key, generation, *, query=None, renew=None):
    """Common metadata-only publisher path for direct and observed link hints.

    Never HTML-fetch an origin forbidden by the existing crawler policy.
    The official same-origin endpoint, robots, shared publisher reservation,
    active demand generation and current source grant are mandatory.
    Link-derived hints carry no raw submitted query.
    """
    from .video_provider_admission import (video_endpoint, verify_video_response,
        persist_public_watch, publisher_video_registry)
    from .video_crawl_runner import open_web_target
    from urllib.parse import urlsplit
    urls = [url for url in dict.fromkeys(urls) if target(url) and not open_web_target(url)]
    if not urls:
        return 0
    registry = publisher_video_registry()
    indexed, attempted = 0, set()
    for url in urls:
        if len(attempted) >= 3:
            break
        endpoint = video_endpoint(url, registry)
        if not endpoint:
            continue
        host = urlsplit(url).hostname
        if host in attempted:
            continue
        origin = 'https://'+host
        with connect() as db:
            if not db.execute("""SELECT 1 FROM mobster_video_demand WHERE fingerprint=%s
                AND generation=%s AND expires_at>now()""",(key,generation)).fetchone():
                break
            grant = db.execute("SELECT enabled,watch_allowed FROM mobster_video_crawl_source WHERE origin=%s",
                               (origin,)).fetchone()
            if grant is not None and not all(grant):
                continue
            if not reserve(db,Provider('oembed:'+sha256(host.encode()).hexdigest(),lambda _:(),90)):
                continue
        attempted.add(host)
        if renew is not None and not renew(key,generation):
            break
        try:
            record = verify_video_response(url,endpoint)
            if not record:
                logging.info('Publisher JSON host=%s no independently verified metadata',host)
                continue
            matches_query = None
            if query is not None:
                candidate = row(record[4],url,provider='verified')
                if len(record)>10 and record[10]:
                    candidate['_publisher_description'] = record[10]
                matches_query = bool(rank(query,[candidate]))
            with connect() as db:
                if db.execute("""SELECT 1 FROM mobster_video_demand WHERE fingerprint=%s
                    AND generation=%s AND expires_at>now() FOR UPDATE""",(key,generation)).fetchone():
                    grant = db.execute("""SELECT enabled,watch_allowed FROM mobster_video_crawl_source
                        WHERE origin=%s FOR UPDATE""",(origin,)).fetchone()
                    if grant is not None and not all(grant):
                        continue
                    admitted = int(persist_public_watch(db,record))
                    indexed += admitted
                    logging.info('Publisher JSON host=%s indexed=%d matches_query=%s linked=%s',
                                 host,admitted,matches_query,query is None)
        except Exception as error:
            logging.info('Publisher JSON host=%s failed=%s',host,type(error).__name__)
    return indexed


class Discovery:
    def __init__(self, connect, secret, sources=None, *, public_index=False):
        self.connect = connect
        self.secret = secret
        self.public_index = public_index
        self.sources = tuple(providers() if sources is None else sources)
        self.capacity = threading.BoundedSemaphore(2)
        self.workers = ThreadPoolExecutor(2, thread_name_prefix='demand')
        self.slots = threading.BoundedSemaphore(5)
        self.network = ThreadPoolExecutor(5, thread_name_prefix='catalogue')
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.worker = None
        self.sitemaps = ThreadPoolExecutor(1, thread_name_prefix="sitemap")
        # Existing PostgreSQL origin leases prevent overlapping validation on
        # the same publisher while unrelated origins progress concurrently.
        self.watch_pool = ThreadPoolExecutor(3, thread_name_prefix='watch-origin')
        self.harvest = None
        self.renewal = None
        self.open_web = None

    def start(self):
        # Lazy startup after Gunicorn fork. Never run from a build/migration.
        with self.lock:
            if self.stopping.is_set():
                return
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(target=self.maintain, daemon=True, name='watch')
                self.worker.start()

    def schedule_maintenance(self):
        """Wake the original durable worker from an authenticated external clock.

        The reservation is shared across instances. It is not a new crawl
        queue, and acceptance does not establish that indexing succeeded.
        """
        if self.stopping.is_set():
            raise RuntimeError("video maintenance is stopping")
        with self.connect() as db:
            if not reserve(db, Provider("scheduled-video-maintenance", lambda _: (), 3600)):
                return False
        self.start()
        self.wake.set()
        return True

    def close(self):
        """Stop the dispatcher and maintenance worker before disposable DB cleanup."""
        self.stopping.set()
        self.wake.set()
        self.workers.shutdown(wait=True, cancel_futures=True)
        if self.worker and self.worker.is_alive():
            self.worker.join()
        self.watch_pool.shutdown(wait=True, cancel_futures=True)
        self.network.shutdown(wait=True, cancel_futures=True)
        self.sitemaps.shutdown(wait=True, cancel_futures=True)

    def consider(self, db, query, results):
        if not insufficient(query, results):
            return 'complete', None
        normalized = ' '.join(unicodedata.normalize('NFKC', query).casefold().split())
        if not public_words(normalized):
            return 'limited', None
        key = hmac.digest(self.secret, b'video-demand-v1\0'+normalized.encode(), sha256)
        generation = uuid.uuid4()
        with db.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='50ms'")
            cur.execute("SET LOCAL statement_timeout='150ms'")
            cur.execute("""INSERT INTO mobster_video_demand AS d
                VALUES (%s,%s,'discovering',now()+interval '90 seconds')
                ON CONFLICT(fingerprint) DO UPDATE SET generation=excluded.generation,
                    state=excluded.state,expires_at=excluded.expires_at
                WHERE d.expires_at<=now() RETURNING generation""", (key, generation))
            if cur.fetchone():
                cur.execute("DELETE FROM mobster_video_validation WHERE fingerprint=%s", (key,))
                return 'discovering', (key, generation, normalized)
            cur.execute("""SELECT CASE WHEN EXISTS (
                SELECT 1 FROM mobster_video_validation WHERE fingerprint=%s AND deadline>now())
                THEN 'discovering' WHEN EXISTS (
                SELECT 1 FROM mobster_video_validation WHERE fingerprint=%s)
                THEN 'partial' ELSE state END FROM mobster_video_demand WHERE fingerprint=%s""",
                        (key, key, key))
            return cur.fetchone()[0], None

    def dispatch(self, ticket):
        if ticket is None:
            return
        if not self.capacity.acquire(False):
            self.done(*ticket[:2], 'unavailable')
            return
        try:
            future = self.workers.submit(self.discover, *ticket)
        except Exception:
            self.capacity.release()
            raise
        future.add_done_callback(lambda _: self.capacity.release())
        return future

    def done(self, key, generation, state):
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE mobster_video_demand SET state=%s,
                expires_at=now()+%s*interval '1 second'
                WHERE fingerprint=%s AND generation=%s""",
                (state, 300 if state in ('complete', 'limited') else 30, key, generation))

    def renew(self, key, generation):
        # One bounded validation attempt may need two publisher fetches.
        # Renew only the current, unexpired generation; never resurrect
        # an expired lookup or overwrite a replacement worker.
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE mobster_video_demand
                SET expires_at=clock_timestamp()+interval '90 seconds'
                WHERE fingerprint=%s AND generation=%s
                    AND state='discovering' AND expires_at>clock_timestamp()
                RETURNING generation""", (key, generation))
            return bool(cur.fetchone())

    def submit(self, provider, word):
        # Wall-clock expiry of a lookup does not necessarily stop a socket
        # read. Keep unfinished requests in the same concurrency budget.
        if not self.slots.acquire(False):
            return None
        try:
            task = self.network.submit(lambda: list(provider.lookup(word)))
        except Exception:
            self.slots.release()
            raise
        task.add_done_callback(lambda _: self.slots.release())
        return task

    def prioritize(self, key, generation, query):
        # Rust snapshots and approved sitemaps can already contain an exact
        # match that is missing a current decision. Revisit it ahead of
        # unrelated background work, even when all network providers fail.
        terms = tokens(_EPISODE.sub(' ', topic_query(query))) or tokens(query)
        if not terms:
            return 0
        from .video_index import retrieval_source
        source = retrieval_source(safe_only=True, public_index=self.public_index)
        with self.connect() as db, db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='750ms'")
            cur.execute(f"""SELECT d.title,d.watch_url FROM mobster_video_search_document d
                JOIN mobster_video_crawl_source s ON s.origin='https://'||d.domain
                WHERE s.enabled AND s.watch_allowed
                  AND d.title_tokens @@ plainto_tsquery('simple',%s)
                  AND NOT EXISTS (SELECT 1 FROM mobster_video_search_safety_review r
                                  WHERE r.canonical_key=d.canonical_key
                                    AND r.classification IN ('blocked','restricted'))
                  AND NOT EXISTS (SELECT 1 FROM {source} g
                                  WHERE g.canonical_key=d.canonical_key
                                    AND g.admission_kind='primary_watch'
                                    AND g.observed_at>=now()-interval '30 days')
                ORDER BY d.observed_at DESC,d.canonical_key LIMIT 24""", (' '.join(terms[:24]),))
            matches = [row(title, url, provider='index') for title, url in cur.fetchall()]
            urls = [r['url'] for r in rank(query, filter(None, matches))]
            cur.execute("""SELECT 1 FROM mobster_video_demand
                WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                        (key, generation))
            if not cur.fetchone():
                return 0
            count = enqueue(db, urls, 2, key)
        # Separate transaction: don't hold origin locks acquired while
        # promoting indexed rows when acquiring the independent hint shortlist.
        with self.connect() as db, db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='750ms'")
            cur.execute("""SELECT 1 FROM mobster_video_demand
                WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                        (key, generation))
            if cur.fetchone():
                try:
                    with db.transaction():
                        count += promote_discovery_hints(db, terms, key,
                            discovery_landing=self.public_index and os.getenv(
                                'MOBSTER_WEB_STRICT_ADMISSION','false').lower() != 'true')
                except Exception as error:
                    logging.warning('Independent frontier promotion deferred=%s', type(error).__name__)
        if count:
            self.wake.set()
        return count

    def verify_endpoints(self, matches, key, generation, query):
        return verify_public_endpoints(self.connect, [r['url'] for r in matches],
                                       key, generation, query=query, renew=self.renew)

    def discover(self, key, generation, query):
        state = 'unavailable'
        queued_total = 0
        try:
            try:
                queued_total = self.prioritize(key, generation, query)
                if queued_total:
                    state = 'partial'
            except Exception:
                logging.warning("Local validation scheduling deferred")
            word = lookup_phrase(query)
            if not word:
                state = 'partial' if queued_total else 'limited'
                return state
            with self.connect() as db:
                allowed = [p for p in self.sources if reserve(db, p)]
            tasks = {task: p for p in allowed if (task := self.submit(p, word)) is not None}
            successes = 0
            withheld = False
            web_attempts = 0
            web_indexed = 0
            # Bound catalogue lookup separately from downstream validation.
            # Slow validation must not discard already-completed provider replies.
            completed, pending = wait(tasks, timeout=8)
            for task in pending:
                task.cancel()
                logging.warning('Video discovery provider=%s lookup deadline', tasks[task].name)
            for task in as_completed(completed):
                provider = tasks[task]
                try:
                    hints = task.result()
                    strict = os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() == 'true'
                    matches = discovery_candidates(query, hints,
                        expand=provider.web_hints and self.public_index and not strict)
                    if provider.web_hints:
                        logging.info('Web discovery provider=%s raw=%d shortlisted=%d',
                                     provider.name, len(hints), len(matches))
                except Exception as error:
                    logging.warning('Video discovery provider=%s failed=%s',
                                    provider.name, type(error).__name__)
                    headers = getattr(error, 'headers', None)
                    retry = headers.get('Retry-After') if headers else None
                    seconds = (int(retry) if retry and retry.isdecimal() and len(retry)<9
                               else 86400 if retry else 60)
                    with self.connect() as db, db.cursor() as cur:
                        cur.execute("""UPDATE mobster_video_provider_budget SET
                            failures=least(10,failures+1),
                            next_at=greatest(next_at,now()+greatest(%s,60*(2^failures))*interval '1 second')
                            WHERE provider=%s""", (seconds, provider.name))
                    continue
                # Independently validate public PeerTube API records, without
                # requiring per-origin editorial grants. Other providers remain hints.
                admitted = 0
                indexed_before = web_indexed
                if provider.name == 'sepia':
                    from .video_provider_admission import verify_peer, persist_peer
                    for hit in matches[:2]:
                        if not hit.get('provider_video_uuid'):
                            continue
                        try:
                            if not self.renew(key, generation):
                                state = 'partial' if queued_total or web_indexed or admitted else 'unavailable'
                                return state
                            verified = verify_peer(hit)
                            if verified is None or not rank(query, [row(verified[4], verified[1], provider='verified')]):
                                continue
                            with self.connect() as db, db.cursor() as cur:
                                cur.execute("""SELECT 1 FROM mobster_video_demand
                                    WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                                    (key, generation))
                                if not cur.fetchone():
                                    break
                                admitted += int(persist_peer(db, verified))
                        except Exception as error:
                            logging.warning('PeerTube validation failed=%s', type(error).__name__)
                if provider.name == 'archive':
                    from .video_provider_admission import verify_archive, persist_public_watch
                    for hit in matches[:2]:
                        try:
                            if not self.renew(key, generation):
                                state = 'partial' if queued_total or web_indexed or admitted else 'unavailable'
                                return state
                            verified = verify_archive(hit)
                            if verified is None:
                                continue
                            candidate = row(verified[4], verified[1], provider='verified')
                            if len(verified)>10 and verified[10]:
                                candidate['_publisher_description'] = verified[10]
                            if not rank(query, [candidate]):
                                continue
                            with self.connect() as db, db.cursor() as cur:
                                cur.execute("""SELECT 1 FROM mobster_video_demand
                                    WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                                    (key, generation))
                                if not cur.fetchone():
                                    break
                                web_indexed += int(persist_public_watch(db, verified))
                        except Exception as error:
                            logging.warning('Archive metadata validation failed=%s', type(error).__name__)
                # Public metadata uses the single durable watch path below.
                # Do not fetch the same publisher twice or delay the entire
                # candidate batch behind two synchronous direct observations.
                # Explicit strict screening retains its separate evidence lane.
                strict_web = os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() == 'true'
                if provider.web_hints and (not self.public_index or strict_web):
                    from .video_provider_admission import (inspect_public_watch, persist_public_watch,
                        persist_screened_watch, eligible_web_screening)
                    from .video_crawl_runner import open_web_target
                    for hit in matches:
                        if web_attempts >= 2:
                            break
                        if not open_web_target(hit['url'], metadata_evidence=crawlable_hint(hit)):
                            continue
                        # Respect explicit registry decisions before the immediate
                        # publisher fetch, not only when attempting persistence.
                        from urllib.parse import urlsplit
                        origin = 'https://' + urlsplit(hit['url']).hostname
                        with self.connect() as db, db.cursor() as cur:
                            cur.execute("SELECT enabled,watch_allowed FROM mobster_video_crawl_source WHERE origin=%s", (origin,))
                            grant = cur.fetchone()
                        if grant is not None and not all(grant):
                            continue
                        web_attempts += 1
                        try:
                            if not self.renew(key, generation):
                                state = 'partial' if queued_total or web_indexed or admitted else 'unavailable'
                                return state
                            verified, rating = inspect_public_watch(
                                hit, public_metadata=self.public_index and not strict_web)
                            if verified is None or not rank(query, [row(verified[4], verified[1], provider='verified')]):
                                continue
                            with self.connect() as db, db.cursor() as cur:
                                cur.execute("""SELECT 1 FROM mobster_video_demand
                                    WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                                    (key, generation))
                                if not cur.fetchone():
                                    break
                                if strict_web and eligible_web_screening(provider.name, rating):
                                    admitted += int(persist_screened_watch(db, verified, provider=provider.name, rating=rating))
                                else:
                                    web_indexed += int(persist_public_watch(db, verified))
                        except Exception as error:
                            logging.warning('Public watch validation failed=%s', type(error).__name__)
                urls = [r['url'] for r in matches if target(r['url'])]
                with self.connect() as db, db.cursor() as cur:
                    cur.execute("""SELECT 1 FROM mobster_video_demand
                        WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                        (key, generation))
                    if not cur.fetchone():
                        state = 'partial' if queued_total or web_indexed or admitted else 'unavailable'
                        return state
                    cur.execute("UPDATE mobster_video_provider_budget SET failures=0 WHERE provider=%s",
                                (provider.name,))
                    # Independently returned web search hints can nominate
                    # new origins through the same public discovery policy.
                    # This schedules validation, never editorial trust.
                    if provider.web_hints:
                        from .video_crawl_runner import nominate_open_web, open_web_target
                        # Filter each candidate before using the existing metadata-
                        # evidence route; unstructured hints retain URL checks.
                        allow_landing = self.public_index and not strict_web
                        urls = [r['url'] for r in matches if open_web_target(
                            r['url'],metadata_evidence=crawlable_hint(r),
                            discovery_landing=allow_landing and r.get('_landing_page_hint') is True)]
                        nominate_open_web(db,urls,metadata_evidence=True,discovery_landing=allow_landing)
                        queued = enqueue(db,urls,2,key,metadata_evidence=True,
                                         discovery_landing=allow_landing,
                                         hint_titles={r['url']:r['title'] for r in matches if r['url'] in urls})
                    else:
                        queued = enqueue(db, urls, 2, key)
                if queued:
                    self.wake.set()
                if provider.web_hints and self.public_index and not strict_web:
                    try:
                        web_indexed += self.verify_endpoints(matches,key,generation,query)
                    except Exception as exc:
                        logging.warning('Publisher JSON failed=%s status=%s',type(exc).__name__,
                                        getattr(exc,'status',getattr(exc,'code',None)))
                queued_total += queued + admitted
                newly_indexed = web_indexed - indexed_before
                withheld |= bool(matches) and queued + admitted + newly_indexed < len(matches)
                successes += 1
                state = 'partial'
                logging.info('video discovery provider=%s eligible_hints=%d queued=%d admitted=%d',
                             provider.name, len(urls), queued, admitted)
            if successes == len(self.sources) and successes:
                # This lookup started because verified coverage was insufficient.
                # Provider completion is not verification or a searchable result.
                state = 'partial' if queued_total or web_indexed else 'limited'
            logging.info('Video discovery outcome=%s providers=%d/%d queued=%d unreviewed_indexed=%d withheld=%s',
                         state, successes, len(self.sources), queued_total, web_indexed, withheld)
        except Exception as error:
            logging.warning('Video discovery interrupted=%s', type(error).__name__)
        finally:
            self.done(key, generation, state)
        return state

    def maintain(self):
        next_scan = 0
        pause = 5
        while not self.stopping.is_set():
            try:
                self.wake.clear()
                if self.stopping.is_set():
                    break
                if time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + 60
                    self.scan()
                # Every task claims a job through the same transactional
                # queue. Source lease/cooldown enforces host fairness.
                public_metadata = (self.public_index and
                    os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() != 'true')
                tasks = [self.watch_pool.submit(run_one, self.connect, public_metadata=True)
                         if public_metadata else self.watch_pool.submit(run_one, self.connect)
                         for _ in range(3)]
                processed = [task.result() for task in as_completed(tasks)]
                if any(processed):
                    pause = 5
                    continue
            except Exception:
                logging.warning('Video maintenance deferred')
            pause = 5 if self.wake.wait(pause) else min(360, pause * 2)

    def scan(self):
        from .video_crawl_runner import run_round, nominate_indexed_origins
        from .video_provider_admission import refresh_peer_once
        # Independent open-web bootstrap uses the existing
        # background executor and cross-instance provider budget.
        if os.getenv('MOBSTER_OPEN_WEB_DISCOVERY', 'true').strip().lower() == 'true':
            from .video_open_web import discover_once
            if self.open_web is None or self.open_web.done():
                if self.open_web is not None:
                    try:
                        self.open_web.result()
                    except Exception as error:
                        logging.warning('Open web discovery failed=%s', type(error).__name__)
                self.open_web = self.sitemaps.submit(discover_once, self.connect)
        if self.renewal is None or self.renewal.done():
            if self.renewal is not None:
                try:
                    self.renewal.result()
                except Exception as error:
                    logging.warning('Provider renewal failed=%s', type(error).__name__)
            self.renewal = self.sitemaps.submit(refresh_peer_once, self.connect)
        if self.harvest is None or self.harvest.done():
            self.harvest = self.sitemaps.submit(run_round, self.connect, max_sources=1)
        with self.connect() as db, db.cursor() as cur:
            cur.execute('DELETE FROM mobster_video_demand WHERE expires_at<=now()')
            nominate_indexed_origins(db)
            enqueue_indexed(db)
