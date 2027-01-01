"""Small per-process dispatcher with cross-instance PostgreSQL coalescing.

Query text lives only for the bounded lookup; after a crash, a new request
can reclaim an expired lookup. Once discovered, watch jobs survive restarts.
"""
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, FIRST_COMPLETED, wait
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import hmac
import logging
import os
import threading
import time
import unicodedata
import uuid

from .video_discovery_providers import (Provider, WebShortlist, crawlable_hint, lookup_phrase,
                                        media_priority, providers, public_words)
from .video_frontier import (available_web_hints, enqueue, enqueue_indexed, nominate_metadata_only,
                             pending_public_fallback, promote_discovery_hints,
                             run_one, validation_delay, watch_origin_gate)
from . import video_metasearch
from .video_search import episode, identity, rank, rank_discoveries, row, tokens, _EPISODE, topic_query, compact_provider_phrase, catalogue_probe_phrase
from .video_watch import landing_target, target


_EMBEDDING_RETRY_SECONDS = 1.0
# Use the serving process log for query-free aggregate provider diagnostics.
_PROVIDER_LOG = logging.getLogger('gunicorn.error')


def normalize_demand(query):
    return ' '.join(unicodedata.normalize('NFKC', query).casefold().split())


def insufficient(query, results):
    """Coverage diagnostic only. A good cached page never cancels discovery."""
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
    Keep strong candidates first, then give new publishers an early turn.
    Retain additional partial video matches behind them. Returning a video
    still requires publisher evidence and the normal serving ranker.
    """
    # Transient coverage can break ties for crawl nominations only.
    rows = list(rows)
    support = {r['url']:r['_hint_coverage'] for r in rows
               if type(r.get('_hint_coverage')) is int}
    if support:
        rows = [{k:v for k,v in r.items() if k != '_hint_coverage'} for r in rows]
    video_hints = [hit for hit in rows if not hit.get('_landing_page_hint')]
    if expand:
        # The public frontier can register only eight new HTML origins
        # from a batch. On a title tie, try direct or structured video
        # leads before opaque pages. The stable ranker still owns intent
        # tiers and publisher diversity. Leave the provider rows intact.
        video_hints.sort(key=lambda hit: hit.get('_web_page_hint') is True)
    if not expand:
        return rank(query, video_hints)
    # Start with the same complete matches as the live gateway.
    ranked = rank_discoveries(query, video_hints)
    from urllib.parse import urlsplit
    known = {identity(hit['url']) for hit in ranked}
    represented = {urlsplit(hit['url']).hostname.removeprefix('www.') for hit in ranked}
    topic = set(tokens(topic_query(query)))
    # Crawl order only. Reserve early checks for likely media pages among
    # complete titles, while the exact title stays first. Serving rank never
    # uses the search provider's labels or the page path as evidence.
    if any(hit.get('_web_page_hint') for hit in video_hints):
        ranked.sort(key=lambda hit: (hit['relevance_tier'] < 95, not media_priority(hit,topic)))
    def hint_score(hit):
        title_count = len(topic.intersection(tokens(hit['title'])))
        coverage = min(len(topic), support.get(hit['url'],0)) if title_count else 0
        # A direct watch link with topical evidence has a better chance
        # than a broad directory at the same coverage. This only orders
        # weak candidates and cannot outrank a serving-quality title.
        direct = int(bool(title_count) and target(hit['url']))
        return (max(coverage,title_count) * (len(topic)+1) + title_count) * 2 + direct
    buckets = {}
    for hit in video_hints:
        url = hit['url']
        if (not target(url, metadata_evidence=crawlable_hint(hit))
                or identity(url) in known):
            continue
        host = urlsplit(url).hostname.removeprefix('www.')
        # The original hit has already passed the discovery URL policy.
        # Generic web landing pages may reveal actual videos via crawl links.
        score = hint_score(hit)
        previous = buckets.get(host)
        if previous is None or score > previous[0]:
            buckets[host] = (score, hit)
    # Try publishers not yet represented by the strong title matches first.
    # This is an ordering pass. Further topical videos remain eligible.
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
        score=hint_score(hit)
        if host not in landings or score>landings[host][0]:
            landings[host]=(score,hit)
    selected=sorted(landings.items(),key=lambda item:(item[0] in represented,-item[1][0]))
    result.extend(hit for _,(_,hit) in selected[:4])
    chosen = {identity(hit['url']) for hit in result}
    # Preserve additional topic-bearing leads from the same response. They
    # share the ordinary frontier batch, leases and per-origin cooldowns.
    for hit in sorted(video_hints, key=hint_score, reverse=True):
        key = identity(hit['url'])
        if key not in chosen and hint_score(hit) and target(
                hit['url'],metadata_evidence=crawlable_hint(hit)):
            chosen.add(key)
            result.append(hit)
    return result


def ready_lookups(tasks, timeout=None):
    """Stream completed lookups immediately, giving ties to web nominations.

    Count every lookup from the same start. A slower web index can finish
    after the catalogue deadline without extending any other lookup.
    A socket that outlives its deadline keeps its slot until completion.
    """
    started = time.monotonic()
    deadlines = {task: started + (provider.lookup_seconds if timeout is None else timeout)
                 for task, provider in tasks.items()}
    pending = set(tasks)
    while pending:
        deadline = min(deadlines[task] for task in pending)
        done, pending = wait(pending, timeout=max(0, deadline-time.monotonic()),
                             return_when=FIRST_COMPLETED)
        if not done:
            expired = {task for task in pending if deadlines[task] <= deadline}
            for task in expired:
                task.cancel()
                logging.warning('Video discovery provider=%s lookup deadline', tasks[task].name)
            pending -= expired
            continue
        yield from sorted(done, key=lambda f: (not tasks[f].web_hints, tasks[f].name))


def reserve(db, provider, *, ticket=False):
    with db.cursor() as cur:
        cur.execute("""INSERT INTO mobster_video_provider_budget AS b(provider,next_at)
            VALUES (%s,now()+%s*interval '1 second')
            ON CONFLICT(provider) DO UPDATE SET next_at=excluded.next_at
            WHERE b.next_at<=now() RETURNING next_at""", (provider.name, provider.interval))
        result = cur.fetchone()
        return (result[0] if result else None) if ticket else bool(result)


def refund_unstarted(db, reservations):
    """Release only a reservation whose outbound lookup never started.

    Compare the actual persisted scheduling timestamp, not just the provider
    name. Never alter a later reservation, retry-after backoff or failure count.
    """
    if not reservations:
        return
    with db.cursor() as cur:
        for provider, stamp in reservations:
            cur.execute("""UPDATE mobster_video_provider_budget SET next_at=clock_timestamp()
                          WHERE provider=%s AND next_at=%s AND failures=0""",
                        (provider.name, stamp))


class Discovery:
    def __init__(self, connect, secret, sources=None, *, public_index=False, semantic=None):
        self.connect = connect
        self.secret = secret
        self.public_index = public_index
        self.semantic = semantic if public_index else None
        self.refresh_needed = threading.Event()
        self.refresh_job = None
        self.sources = tuple(providers(public_index=public_index) if sources is None else sources)
        # Keep two active demands; public submissions may wait in a small
        # in-memory FIFO rather than being discarded immediately. No extra
        # provider threads, persistence of query text, or publisher calls.
        self.capacity = threading.BoundedSemaphore(6 if public_index else 2)
        self.workers = ThreadPoolExecutor(2, thread_name_prefix='demand')
        self.slots = threading.BoundedSemaphore(5)
        self.network = ThreadPoolExecutor(5, thread_name_prefix='catalogue')
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        # Short-lived recall by identity only. Never cache result rows, snippets,
        # profiles or query text. Each read rechecks the current public view.
        self._recent = OrderedDict()
        # Publisher-owned API results are shared only for their declared
        # HTTP public-cache lifetime (at most 120s), not indexed as 30-day rows.
        self._recent_catalogue = OrderedDict()
        # A wakeup contains no query, publisher or result data. Workers on
        # other instances are covered by a final read at the same deadline.
        self._watch_change = Future()
        self._embedding_change = threading.Event()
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
                if any(p.name == 'searxng' for p in self.sources):
                    video_metasearch.warm()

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

    def request_stop(self):
        """Stop submitting work before process shutdown, without waiting for I/O."""
        self.stopping.set()
        with self.lock:
            if not self._watch_change.done():
                self._watch_change.set_result(None)
            self._embedding_change.set()
        self.wake.set()

    def close(self):
        """Stop and join all executors before disposable DB cleanup."""
        self.request_stop()
        self.workers.shutdown(wait=True, cancel_futures=True)
        if self.worker and self.worker.is_alive():
            self.worker.join()
        self.watch_pool.shutdown(wait=True, cancel_futures=True)
        self.network.shutdown(wait=True, cancel_futures=True)
        self.sitemaps.shutdown(wait=True, cancel_futures=True)
        if any(p.name == 'searxng' for p in self.sources):
            video_metasearch.close()

    def _fingerprint(self, normalized):
        return hmac.digest(self.secret, b'video-demand-v1\0'+normalized.encode(), sha256)

    def progress(self, db, query):
        """Read progress without creating or extending demand or reserving a lookup."""
        normalized = normalize_demand(query)
        if not public_words(normalized):
            return 'limited', None
        key = self._fingerprint(normalized)
        state = self.status(db, key)
        if (not self.public_index or state not in ('discovering', 'partial')
                or os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() == 'true'):
            return state, None
        # A query-linked ready watch job is also pending, even if its
        # publisher cooldown has already elapsed. Expose one bounded follow-up
        # for empty result pages without re-submitting the query. Never expose
        # a URL, host, digest or exact time.
        # Ignore leased work, failed jobs and background queue entries.
        # Do not let a short HTML host delay mask an outstanding official
        # metadata reservation when the client has only one read left.
        from .video_discovery_urls import html_origin_predicate
        with db.cursor() as cur:
            cur.execute(f"""SELECT greatest(1,ceil(extract(epoch FROM (greatest(
                    j.due,s.watch_after,s.lease_until)-now()))/5)::int)
                FROM mobster_video_validation v
                JOIN mobster_video_demand d USING(fingerprint)
                JOIN mobster_video_watch_job j USING(watch_url)
                JOIN mobster_video_crawl_source s USING(origin)
                WHERE v.fingerprint=%s AND d.expires_at>now()
                  AND s.enabled AND s.watch_allowed
                  AND (j.priority=2 OR {pending_public_fallback()})
                  AND j.outcome IS NULL AND j.lease_id IS NULL
                  AND greatest(j.due,s.watch_after,s.lease_until)<=now()+interval '90 seconds'
                  AND greatest(j.due,s.watch_after,s.lease_until)<d.expires_at
                  AND NOT EXISTS (SELECT 1 FROM mobster_video_watch_job active
                      WHERE active.origin=j.origin AND active.lease_until>now())
                ORDER BY ({html_origin_predicate('s.origin')}), j.priority DESC,
                         greatest(j.due,s.watch_after,s.lease_until) LIMIT 1""", (key,))
            row = cur.fetchone()
            buckets = row[0] if row else None
        # One extra bucket for verification after the publisher becomes due.
        return state, (buckets+1)*5 if buckets and 1 <= buckets <= 18 else None

    def remember(self, key, matches):
        if not self.public_index:
            return
        keys = [identity(r['url']) for r in matches if not r.get('_landing_page_hint')]
        if not keys:
            return
        with self.lock:
            now = time.monotonic()
            while self._recent and next(iter(self._recent.values()))[0] <= now:
                self._recent.popitem(last=False)
            _, previous = self._recent.pop(key, (0, ()))
            # Keep some room for later engines even if one returned a full batch.
            unique = dict.fromkeys([*keys[:12], *previous])
            self._recent[key] = (now + 120, tuple(unique)[:48])
            if len(self._recent) > 128:
                self._recent.popitem(last=False)

    def recent_keys(self, query):
        if not self.public_index or not public_words(query):
            return ()
        key = self._fingerprint(normalize_demand(query))
        with self.lock:
            expires, keys = self._recent.get(key, (0, ()))
            return keys if expires > time.monotonic() else ()

    def remember_catalogue(self, key, batch):
        from .video_dailymotion import CatalogueBatch
        if not self.public_index or not isinstance(batch, CatalogueBatch) or not batch:
            return
        with self.lock:
            now = time.monotonic()
            if batch.expires_at <= now:
                return
            for old_key, (expires, _) in list(self._recent_catalogue.items()):
                if expires <= now:
                    self._recent_catalogue.pop(old_key, None)
            self._recent_catalogue.pop(key, None)
            self._recent_catalogue[key] = (min(batch.expires_at, now+120),
                tuple(dict(row) for row in batch[:20]))
            while len(self._recent_catalogue) > 128:
                self._recent_catalogue.popitem(last=False)
            if not self._watch_change.done():
                self._watch_change.set_result(None)
            self._watch_change = Future()

    def recent_catalogue(self, db, query):
        """Return only fresh publisher-proven rows after checking live exclusions."""
        if not self.public_index or not public_words(query):
            return []
        key = self._fingerprint(normalize_demand(query))
        with self.lock:
            expires, rows = self._recent_catalogue.get(key, (0, ()))
            if expires <= time.monotonic():
                self._recent_catalogue.pop(key, None)
                return []
            rows = [dict(r) for r in rows]
        if not rows:
            return []
        # No client-supplied URLs or domains; these identities came from the
        # fixed Dailymotion publisher catalogue. Fail closed on DB failure.
        with db.cursor() as cur:
            cur.execute("""SELECT EXISTS(SELECT 1 FROM mobster_video_crawl_source
                         WHERE origin='https://www.dailymotion.com' AND NOT enabled)
                      OR EXISTS(SELECT 1 FROM mobster_video_crawl_source
                         WHERE origin='https://dailymotion.com' AND NOT enabled)""")
            if cur.fetchone()[0]:
                return []
            cur.execute("""SELECT canonical_key FROM mobster_video_search_safety_review
                         WHERE canonical_key=ANY(%s::text[])
                           AND classification IN ('blocked','restricted')""",
                        ([identity(r['url']) for r in rows],))
            denied = {r[0] for r in cur.fetchall()}
        if expires <= time.monotonic():
            return []
        return [r for r in rows if identity(r['url']) not in denied]

    def consider(self, db, query, results=None):
        """Reserve a public submission independently of any cached results."""
        normalized = normalize_demand(query)
        if not public_words(normalized):
            return 'limited', None
        key = self._fingerprint(normalized)
        generation = uuid.uuid4()
        with db.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='50ms'")
            cur.execute("SET LOCAL statement_timeout='150ms'")
            # ON CONFLICT ... DO UPDATE locks even a live row that the
            # WHERE clause excludes. Coalesce an in-flight transaction
            # without waiting on its row. The HMAC remains the unique key.
            cur.execute("SELECT pg_try_advisory_xact_lock(%s::bigint)",
                        (int.from_bytes(key[:8], 'big', signed=True),))
            if not cur.fetchone()[0]:
                return 'discovering', None
            cur.execute("""SELECT 1 FROM mobster_video_demand
                WHERE fingerprint=%s AND expires_at>now()""", (key,))
            if cur.fetchone():
                return self.status(db,key), None
            cur.execute("""INSERT INTO mobster_video_demand AS d
                VALUES (%s,%s,'discovering',now()+interval '90 seconds')
                ON CONFLICT(fingerprint) DO UPDATE SET generation=excluded.generation,
                    state=excluded.state,expires_at=excluded.expires_at
                WHERE d.expires_at<=now() RETURNING generation""", (key, generation))
            if cur.fetchone():
                cur.execute("DELETE FROM mobster_video_validation WHERE fingerprint=%s", (key,))
                return 'discovering', (key, generation, normalized)
        return self.status(db,key), None

    @staticmethod
    def status(db,key):
        """Read committed publisher work without reserving another lookup."""
        with db.cursor() as cur:
            cur.execute("""SELECT CASE WHEN EXISTS (
                SELECT 1 FROM mobster_video_validation WHERE fingerprint=%s AND deadline>now())
                THEN 'discovering' WHEN EXISTS (
                SELECT 1 FROM mobster_video_validation WHERE fingerprint=%s)
                THEN 'partial' ELSE state END FROM mobster_video_demand
                WHERE fingerprint=%s AND expires_at>now()""", (key,key,key))
            current=cur.fetchone()
            return current[0] if current else 'partial'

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
        # Search engines can finish before the first publisher slot opens.
        # Allow one publisher interval for pending public work. Neither a
        # refresh nor a late child may renew the completed generation.
        pending_public = (state == 'partial' and self.public_index and
                          os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() != 'true')
        with self.connect() as db, db.cursor() as cur:
            cur.execute("""UPDATE mobster_video_demand d SET state=%s,
                expires_at=now()+CASE WHEN %s AND EXISTS (
                    SELECT 1 FROM mobster_video_validation v WHERE v.fingerprint=d.fingerprint
                ) THEN interval '90 seconds' ELSE %s*interval '1 second' END
                WHERE fingerprint=%s AND generation=%s
                    AND state='discovering' AND expires_at>now()""",
                (state, pending_public, 300 if state in ('complete', 'limited') else 30,
                 key, generation))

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

    def _submit_network(self, operation):
        # Wall-clock expiry of a lookup does not necessarily stop a socket
        # read. Keep unfinished requests in the same concurrency budget.
        if not self.slots.acquire(False):
            return None
        try:
            task = self.network.submit(operation)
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
        from .video_index import demand_predicate, retrieval_source
        predicate, params = demand_predicate(terms)
        source = retrieval_source(safe_only=True, public_index=self.public_index)
        public_metadata = (self.public_index and
            os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() != 'true')
        with self.connect() as db, db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='750ms'")
            # Take a turn per publisher before limiting the shortlist.
            # Prefer claimable jobs within a turn. Keep publisher waits
            # intact and leave jobs on retry backoff out of the budget.
            cur.execute(f"""SELECT d.title,d.watch_url FROM mobster_video_search_document d
                JOIN mobster_video_crawl_source s ON s.origin='https://'||d.domain
                LEFT JOIN mobster_video_watch_job j ON j.watch_url=d.watch_url
                WHERE s.enabled AND s.watch_allowed {watch_origin_gate(public_metadata)}
                  AND (j.watch_url IS NULL OR j.due<=statement_timestamp())
                  AND d.title_tokens @@ ({predicate})
                  AND NOT EXISTS (SELECT 1 FROM mobster_video_search_safety_review r
                                  WHERE r.canonical_key=d.canonical_key
                                    AND r.classification IN ('blocked','restricted'))
                  AND NOT EXISTS (SELECT 1 FROM {source} g
                                  WHERE g.canonical_key=d.canonical_key
                                    AND g.admission_kind='primary_watch'
                                    AND g.observed_at>=now()-interval '30 days')
                ORDER BY row_number() OVER (PARTITION BY d.domain ORDER BY
                    coalesce(j.lease_until>statement_timestamp(),false),
                    d.observed_at DESC,d.canonical_key),
                    greatest(s.watch_after,s.lease_until,j.lease_until)>statement_timestamp(),
                    d.observed_at DESC,d.canonical_key LIMIT 24""", params)
            matches = [row(title, url, provider='index') for title, url in cur.fetchall()]
            urls = [r['url'] for r in rank(query, filter(None, matches))]
            cur.execute("""SELECT 1 FROM mobster_video_demand
                WHERE fingerprint=%s AND generation=%s AND expires_at>now() FOR UPDATE""",
                        (key, generation))
            if not cur.fetchone():
                return 0
            count = enqueue(db, urls, 2, key, live_expansion=public_metadata)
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
                            public_metadata=public_metadata)
                except Exception as error:
                    logging.warning('Independent frontier promotion deferred=%s', type(error).__name__)
        if count:
            self.wake.set()
        return count

    def _publisher_enabled(self, url, *, html=False):
        """Honor publisher opt-outs before I/O as well as at persistence."""
        from urllib.parse import urlsplit
        origin = 'https://' + urlsplit(url).hostname
        with self.connect() as db:
            grant = db.execute("""SELECT enabled,watch_allowed FROM mobster_video_crawl_source
                WHERE origin=%s""", (origin,)).fetchone()
        # API-only validation follows the same enabled flag as peer refresh.
        # It never grants watch-page crawling permission.
        return grant is None or (grant[0] and (not html or grant[1]))

    def _public_catalogue_turn(self, matches, hints):
        """Spend the existing two checks on new, independently verifiable URLs."""
        # A publisher may name the creator only on its own metadata page.
        # Try such leads after ranked titles. They still have to match using
        # verified fields, and the original title ranking stays unchanged.
        candidates = {}
        for hit in (*matches, *hints):
            candidates.setdefault(identity(hit['url']), hit)
        if not candidates:
            return []
        with self.connect() as db, db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='750ms'")
            cur.execute("""SELECT d.canonical_key FROM mobster_video_search_document d
                WHERE d.canonical_key=ANY(%s) AND (
                    (d.admission_kind='primary_watch'
                     AND d.observed_at BETWEEN now()-interval '1 day' AND clock_timestamp())
                    OR EXISTS (SELECT 1 FROM mobster_video_search_safety_review r
                               WHERE r.canonical_key=d.canonical_key
                                 AND r.classification IN ('blocked','restricted')))""",
                        (list(candidates),))
            for (checked,) in cur.fetchall():
                candidates.pop(checked, None)
        return list(candidates.values())

    def _verify_catalogue(self, key, generation, query, provider, hints):
        """Verify sequentially per input, never hold a connection during I/O."""
        from .video_provider_admission import (verify_peer, persist_peer,
                                               verify_archive, persist_public_watch)
        peer = provider.name in ('sepia', 'searxng')
        commons = provider.name == 'wikimedia'
        public = self.public_index and os.getenv('MOBSTER_WEB_STRICT_ADMISSION','false').lower()!='true'
        persist = persist_peer if peer and not public else persist_public_watch
        matches = discovery_candidates(query, hints)
        # Sort nominations from the original typed provider hits so the
        # public ranker's evidence stripping does not drop verified metadata.
        if commons:
            originals = {identity(hit['url']): hit for hit in hints}
            matches = [originals[identity(hit['url'])] for hit in matches]
        pending = self._public_catalogue_turn(matches, hints) if public else matches
        accepted = 0
        for hit in pending[:(6 if commons else 2)]:
            if peer and not hit.get('provider_video_uuid'):
                continue
            try:
                if not self._publisher_enabled(hit['url']):
                    continue
                if not self.renew(key, generation):
                    break
                if commons:
                    # The publisher's own bounded catalogue search has
                    # already supplied verified videoinfo. Not a third-party
                    # search snippet. Verify the tuple is bound to this hit.
                    verified = hit.get('_commons_record')
                    if (not public or not isinstance(verified,tuple)
                            or len(verified)!=11 or verified[0]!=identity(hit['url'])
                            or verified[1]!=hit['url'] or verified[3]!='commons.wikimedia.org'):
                        continue
                else:
                    verified = verify_peer(hit, public_metadata=public) if peer else verify_archive(hit)
                if verified is None:
                    continue
                candidate = row(verified[4], verified[1], provider='verified')
                if not candidate:
                    continue
                if len(verified)>10 and verified[10]:
                    candidate['_publisher_description'] = verified[10]
                if not rank(query, [candidate]):
                    continue
                with self.connect() as db, db.cursor() as cur:
                    cur.execute("""SELECT 1 FROM mobster_video_demand
                        WHERE fingerprint=%s AND generation=%s AND state='discovering'
                          AND expires_at>clock_timestamp() FOR UPDATE""", (key, generation))
                    if not cur.fetchone():
                        break
                    written = int(persist(db, verified))
                accepted += written
                if written and self.semantic:
                    self.refresh_needed.set()
                    self.wake.set()
            except Exception as error:
                logging.warning('Catalogue validation provider=%s failed=%s',
                                provider.name, type(error).__name__)
        return matches, accepted

    def _lookups(self, tasks, key, generation, query):
        # A slow web lookup must not postpone API verification, and slow
        # publisher checks must not block web nominations. Reuse the same
        # five network threads. No additional calls or per-origin fan-out.
        checks = []
        for task in ready_lookups(tasks):
            provider = tasks[task]
            if (not provider.web_hints and provider.name in ('sepia','archive','wikimedia')
                    and not task.cancelled() and task.exception() is None):
                checks.append((task, self.network.submit(self._verify_catalogue,
                    key, generation, query, provider, task.result())))
            else:
                yield task, None
        yield from checks

    def reserve_inputs(self, key, generation, *, tickets=False):
        """Allow a second submission to survive a short shared lookup cooldown."""
        def collect(db):
            if not tickets:
                return [p for p in self.sources if reserve(db, p)]
            return [(p, stamp) for p in self.sources
                    if (stamp := reserve(db, p, ticket=True)) is not None]
        with self.connect() as db:
            # A queued demand can expire before a worker is available.
            # Never dispatch provider I/O for a stale or replaced generation.
            if tickets and not db.execute("""SELECT 1 FROM mobster_video_demand
                    WHERE fingerprint=%s AND generation=%s AND state='discovering'
                      AND expires_at>clock_timestamp() FOR UPDATE""", (key,generation)).fetchone():
                return []
            allowed = collect(db)
            if allowed or not self.sources:
                return allowed
            # A user can submit a new phrase immediately after a prior
            # search. Wait only for ordinary pacing, never a failed lookup.
            # Do not hold a connection, a lease or a network slot while idle.
            delay = db.execute("""SELECT extract(epoch FROM min(next_at)-clock_timestamp())
                FROM mobster_video_provider_budget WHERE provider=ANY(%s)
                  AND failures=0""", ([p.name for p in self.sources],)).fetchone()[0]
        if delay is None or delay > 5 or self.stopping.wait(max(0, float(delay)) + 0.01):
            return []
        # Recheck ownership and every shared reservation after sleeping.
        # Another instance may already have claimed the next slot.
        with self.connect() as db:
            if not db.execute("""SELECT 1 FROM mobster_video_demand
                    WHERE fingerprint=%s AND generation=%s AND state='discovering'
                      AND expires_at>clock_timestamp() FOR UPDATE""", (key, generation)).fetchone():
                return []
            return collect(db)

    def _dispatch_inputs(self, key, generation, word):
        # Reservation is cross-instance; local executor saturation is not an
        # upstream request. Never burn a provider cooldown for unstarted work.
        allowed = sorted(self.reserve_inputs(key, generation, tickets=True),
                         key=lambda pair: not pair[0].web_hints)
        tasks, unused = {}, []
        # Compute the optional lexical catalogue probe once per demand.
        catalogues = {'archive','sepia','searxng','wikimedia','dailymotion'}
        catalogue_word = word
        if self.public_index and any(p.name in catalogues for p,_ in allowed):
            catalogue_word = lookup_phrase(catalogue_probe_phrase(word)) or word
        for provider, stamp in allowed:
            # Web indexes receive the compact complete intent. Lexical
            # video catalogues may use a bounded multi-concept probe; no
            # extra request, source whitelist or query-specific rank boost.
            phrase = catalogue_word if provider.name in catalogues else word
            try:
                task = self._submit_network(lambda p=provider, q=phrase: p.fetch(q))
            except RuntimeError:
                task = None
            if task is None:
                unused.append((provider, stamp))
            else:
                tasks[task] = provider
        if unused:
            try:
                with self.connect() as db:
                    refund_unstarted(db, unused)
            except Exception as error:
                logging.warning('Unstarted provider reservation release deferred=%s', type(error).__name__)
        return tasks

    def discover(self, key, generation, query):
        state = 'unavailable'
        queued_total = 0
        try:
            word = lookup_phrase(query)
            if not word:
                state = 'limited'
                return state
            # One query per existing provider, no extra translated variants.
            # Preserve the original query for recall and relevance, and run
            # the compact phrase through the same outbound privacy gate.
            projected = lookup_phrase(compact_provider_phrase(word))
            if projected:
                word=projected
            try:
                tasks = self._dispatch_inputs(key, generation, word)
            except Exception as error:
                logging.warning('Discovery reservation unavailable=%s', type(error).__name__)
                tasks = {}
            # Start network I/O before slower local promotion and refresh work.
            try:
                queued_total = self.prioritize(key, generation, query)
                if queued_total:
                    state = 'partial'
            except Exception:
                logging.warning("Local validation scheduling deferred")
            # An official endpoint is still mandatory for metadata-only jobs.
            # Overlap the fixed, query-free registry read with opted-in web
            # lookups. Use only a spare slot after all lookups are submitted.
            grants = os.getenv('MOBSTER_FREE_URL_DISCOVERY', '').split(',')
            if (self.public_index and os.getenv('MOBSTER_WEB_STRICT_ADMISSION','false').lower() != 'true'
                    and any(p.web_hints and p.name in grants for p in tasks.values())):
                from .video_provider_admission import publisher_video_registry
                self._submit_network(publisher_video_registry)
            successes = 0
            withheld = False
            web_attempts = 0
            web_indexed = 0
            direct_count = 0
            peer_check = None
            for task, check in self._lookups(tasks, key, generation, query):
                provider = tasks[task]
                try:
                    hints = task.result()
                    strict = os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() == 'true'
                    verified_count = 0
                    if provider.name == 'dailymotion':
                        # The official endpoint provides primary evidence in
                        # one response, unlike generic metasearch URLs.
                        if self.public_index and not strict and self.renew(key, generation):
                            self.remember_catalogue(key, hints)
                            direct_count += len(hints)
                            with self.connect() as db, db.cursor() as cur:
                                cur.execute("UPDATE mobster_video_provider_budget SET failures=0 WHERE provider=%s",
                                            (provider.name,))
                            successes += 1
                            state = 'partial'
                            _PROVIDER_LOG.info('video discovery provider=dailymotion direct_public_metadata=%d',len(hints))
                        continue
                    if provider.name == 'searxng':
                        # Preserve the independent PeerTube API verification lane.
                        # Queue watch pages now, even if a peer API is slow.
                        peers = [hit for hit in hints if hit.get('provider_video_uuid')]
                        if peers:
                            peer_check = self.network.submit(self._verify_catalogue,
                                key, generation, query, provider, peers)
                        matches = discovery_candidates(query, hints, expand=self.public_index and not strict)
                    elif check is not None:
                        matches, verified_count = check.result()
                    else:
                        matches = discovery_candidates(query, hints,
                            expand=provider.web_hints and self.public_index and not strict)
                except video_metasearch.Busy:
                    # A concurrent search owns the only local CLI slot.
                    # Keep the ordinary shared pacing without failure backoff.
                    continue
                except Exception as error:
                    # Never log a response body, exception text or submitted phrase.
                    categories = {
                        'profile fallback':'profile_fallback',
                        'Tavily free-credit or spending status unverified':'free_credit_unverified',
                        'Tavily credential unavailable or ambiguous':'credential_unavailable',
                        'Commons metadata unavailable':'catalogue_unavailable',
                    }
                    reason = (categories.get(str(error),type(error).__name__)
                              if type(error) is ValueError else type(error).__name__)
                    logging.warning('Video discovery provider=%s failed=%s',
                                    provider.name, reason)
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
                indexed_before = web_indexed
                admitted = verified_count if provider.name == 'sepia' else 0
                if provider.name in ('archive','wikimedia'):
                    web_indexed += verified_count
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
                        if not self._publisher_enabled(hit['url'], html=True):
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
                        if allow_landing and isinstance(hints, WebShortlist) and hints.alternatives:
                            try:
                                with db.transaction():
                                    available = available_web_hints(db, hints)
                                if available is not hints:
                                    matches = discovery_candidates(query, available, expand=True)
                            except Exception as error:
                                logging.warning('Web shortlist refill unavailable=%s', type(error).__name__)
                        urls = [r['url'] for r in matches if open_web_target(
                            r['url'],metadata_evidence=crawlable_hint(r),
                            discovery_landing=allow_landing and r.get('_landing_page_hint') is True)]
                        origins = nominate_open_web(db,urls,metadata_evidence=True,discovery_landing=allow_landing)
                        # Keep the original nomination order across transports.
                        # Two separate inserts put even the best metadata lead
                        # behind every weak landing page in the same response.
                        metadata = nominate_metadata_only(db,[r['url'] for r in matches]) if allow_landing else ()
                        eligible = set(urls).union(metadata)
                        ordered = [r['url'] for r in matches if r['url'] in eligible]
                        hosts = {r['domain'].removeprefix('www.') for r in matches if r['url'] in eligible}
                        alternatives = getattr(hints, 'alternatives', ())
                        received_hosts = {r['domain'].removeprefix('www.')
                                          for r in [*hints, *alternatives]}
                        shortlisted_hosts = {r['domain'].removeprefix('www.') for r in matches}
                        _PROVIDER_LOG.info('Web discovery provider=%s initial=%d alternatives=%d '
                                           'received_hosts=%d shortlisted=%d shortlisted_hosts=%d '
                                           'candidate_hosts=%d new_html_origins=%d',
                                           provider.name, len(hints), len(alternatives), len(received_hosts),
                                           len(matches), len(shortlisted_hosts),len(hosts),origins)
                        queued = enqueue(db,ordered,2,key,metadata_evidence=True,
                                         discovery_landing=allow_landing,deferred_metadata=metadata,
                                         public_results=allow_landing,live_expansion=allow_landing,
                                         hint_titles={r['url']:r['title'] for r in matches if r['url'] in eligible})
                    else:
                        queued = enqueue(db, urls, 2, key, live_expansion=self.public_index and not strict_web)
                self.remember(key, matches)
                if self.semantic and check is None and (admitted or web_indexed > indexed_before):
                    self.refresh_needed.set()
                    self.wake.set()
                if queued:
                    self.wake.set()
                queued_total += queued + admitted
                newly_indexed = web_indexed - indexed_before
                withheld |= bool(matches) and queued + admitted + newly_indexed < len(matches)
                successes += 1
                state = 'partial'
                _PROVIDER_LOG.info('video discovery provider=%s received=%d matched=%d eligible_hints=%d queued=%d admitted=%d public_indexed=%d',
                             provider.name, len(hints), len(matches), len(urls), queued, admitted, newly_indexed)
            if peer_check is not None:
                _, peer_count = peer_check.result()
                queued_total += peer_count
            if successes == len(self.sources) and successes:
                # Provider completion is not verification or a searchable result.
                state = 'partial' if queued_total or web_indexed or direct_count else 'limited'
            _PROVIDER_LOG.info('Video discovery outcome=%s providers=%d/%d queued=%d unreviewed_indexed=%d withheld=%s',
                         state, successes, len(self.sources), queued_total, web_indexed, withheld)
        except Exception as error:
            logging.warning('Video discovery interrupted=%s', type(error).__name__)
        finally:
            self.done(key, generation, state)
        return state

    def embedding_checkpoint(self):
        """Capture before dispatch. Only committed public embeddings signal a read."""
        with self.lock:
            if not self.semantic or self.stopping.is_set():
                return None
            return self._embedding_change

    def _refresh(self, *, retry_on_contention=True):
        # Do not block the request, the dispatcher or the sitemap worker on
        # model loading. Process only committed rows from the public view.
        from .video_semantic_search import refresh_public
        try:
            result = refresh_public(self.connect, self.semantic[0])
            # Another process may have selected its batch just before our
            # observation committed. Only lock contention merits a short
            # retry. The connection is already closed at this point.
            if result is None and retry_on_contention:
                return time.monotonic() + _EMBEDDING_RETRY_SECONDS
            if result and result['written']:
                # refresh_public has exited its database context and committed.
                with self.lock:
                    self._embedding_change.set()
                    self._embedding_change = threading.Event()
                if result['next_after_key']:
                    self.refresh_needed.set()
        except Exception as error:
            # A busy encoder, absent optional schema or model failure will
            # retry on a later observation or scan. Lexical serving continues.
            logging.warning('Semantic refresh deferred=%s',type(error).__name__)

    def maintain(self):
        next_scan = 0
        retry_at = None
        pause = 5
        active = set()
        # Report completed queue turns, not indexed-video counts: a completed
        # turn may instead withdraw or retry a candidate. No URLs or queries.
        next_report = time.monotonic() + 60
        completed_turns = empty_turns = failed_turns = 0
        while not self.stopping.is_set():
            if time.monotonic() >= next_report:
                _PROVIDER_LOG.info(
                    'Video maintenance turns completed=%d empty=%d failed=%d in_flight=%d',
                    completed_turns, empty_turns, failed_turns, len(active))
                completed_turns = empty_turns = failed_turns = 0
                next_report = time.monotonic() + 60
            delay = pause
            stage = 'scan'
            try:
                self.wake.clear()
                if self.stopping.is_set():
                    break
                if time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + 60
                    if self.semantic:
                        self.refresh_needed.set()
                    try:
                        self.scan()
                    except Exception as error:
                        # A failed periodic scan must not delay already queued
                        # jobs. The next scan keeps its normal one-minute slot.
                        logging.warning('Video maintenance deferred stage=scan error=%s',
                                        type(error).__name__)
                stage = 'refresh'
                if self.refresh_job is not None and self.refresh_job.done():
                    # Drop the completed handle before reading its result.
                    # An exceptional future must not poison every later pass.
                    completed, self.refresh_job = self.refresh_job, None
                    retry_at = completed.result()
                if (self.semantic and self.refresh_job is None
                        and (retry_at is None or time.monotonic() >= retry_at)):
                    # Coalesce any new observations into the same attempt.
                    # A retry without new work cannot schedule another retry.
                    requested = self.refresh_needed.is_set()
                    if requested or retry_at is not None:
                        if requested:
                            self.refresh_needed.clear()
                        retry_at = None
                        self.refresh_job = self.watch_pool.submit(
                            self._refresh, retry_on_contention=requested)
                        self.refresh_job.add_done_callback(lambda _: self.wake.set())
                public_metadata = (self.public_index and
                    os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() != 'true')
                stage = 'watch'
                # Each slot independently returns to the same leased queue.
                # An idle slot waits for real work instead of spinning while
                # a different publisher is still responding.
                for _ in range(3-len(active)):
                    if public_metadata:
                        task = self.watch_pool.submit(run_one, self.connect, public_metadata=True)
                    else:
                        task = self.watch_pool.submit(run_one, self.connect)
                    active.add(task)
                    task.add_done_callback(self._watch_finished)
                # Bound the wait so shutdown, scans and aggregate diagnostics
                # remain responsive even while all publisher slots are busy.
                done, active = wait(active, timeout=1, return_when=FIRST_COMPLETED)
                if self.stopping.is_set():
                    break
                if not done:
                    continue
                processed = False
                for task in done:
                    try:
                        completed = bool(task.result())
                        processed |= completed
                        completed_turns += int(completed)
                        empty_turns += int(not completed)
                    except Exception as exc:
                        failed_turns += 1
                        logging.warning('Watch job deferred=%s', type(exc).__name__)
                if processed:
                    pause = 5
                    continue
                if not self.wake.is_set() and not self.stopping.is_set():
                    stage = 'idle'
                    with self.connect() as db:
                        delay = validation_delay(db, pause, public_metadata=public_metadata)
            except Exception as error:
                if self.stopping.is_set():
                    break
                logging.warning('Video maintenance deferred stage=%s error=%s',
                                stage, type(error).__name__)
            # An idle worker must still honour the next scheduled scan.
            wake_at = min(next_scan, retry_at) if retry_at is not None else next_scan
            delay = min(delay, max(0, wake_at-time.monotonic()))
            pause = 5 if self.wake.wait(delay) else min(60, pause * 2)

    def watch_checkpoint(self):
        """Capture before reading PostgreSQL so a concurrent commit is not lost."""
        with self.lock:
            if self.stopping.is_set() or not self.worker or not self.worker.is_alive():
                return None
            return self._watch_change

    def _watch_finished(self, task):
        # A miss must not wake another empty claim in a busy loop.
        if not task.cancelled() and task.exception() is None and task.result():
            with self.lock:
                if not self.stopping.is_set():
                    self._watch_change.set_result(None)
                    self._watch_change = Future()
            if self.semantic:
                self.refresh_needed.set()
            self.wake.set()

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
                public = self.public_index and os.getenv('MOBSTER_WEB_STRICT_ADMISSION','false').lower()!='true'
                self.open_web = self.sitemaps.submit(discover_once, self.connect, public_metadata=public)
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
            public = self.public_index and os.getenv(
                'MOBSTER_WEB_STRICT_ADMISSION','false').lower()!='true'
            nominate_indexed_origins(db, public_metadata=public)
            enqueue_indexed(db, public_metadata=public)
