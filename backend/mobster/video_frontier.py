"""Transactional watch-page queue shared by API processes and sitemap imports."""
from datetime import datetime, timezone
import uuid
import logging
from urllib.parse import urlsplit

from .crawled_video_snapshot import import_snapshot
from .video_search import episode, identity, tokens
from .video_sitemap_crawler import PublisherHTTPError
from .video_watch import DiscoveryLanding, InconclusiveWatch, PermanentWatchMove, landing_target, observe, target


def enqueue(db, urls, priority, fingerprint=None, *, metadata_evidence=False, hint_titles=None,
            discovery_landing=False):
    pending = 0
    with db.cursor() as cur:
        # Retain relevance order when choosing the bounded candidate set.
        # Acquire origin locks in deterministic order to avoid cross-query deadlocks.
        candidates = list(dict.fromkeys(url for url in urls
            if target(url,metadata_evidence=metadata_evidence)
            or discovery_landing and landing_target(url)))[:128]
        origins = sorted({"https://" + urlsplit(url).hostname for url in candidates})
        if not origins:
            return 0
        cur.execute("""SELECT origin FROM mobster_video_crawl_source
            WHERE origin=ANY(%s) AND enabled AND watch_allowed
            ORDER BY origin FOR UPDATE""", (origins,))
        permitted = {origin for origin, in cur.fetchall()}
        selected = [url for url in candidates
                    if "https://" + urlsplit(url).hostname in permitted][:24]
        for url in selected:
            origin = "https://" + urlsplit(url).hostname
            if origin not in permitted:
                continue
            # Discovery-only terms never become a search document. The live
            # watch observer must independently establish primary video evidence.
            title = (hint_titles or {}).get(url)
            terms = ' '.join(tokens(title[:300])[:48])[:300] if isinstance(title, str) else None
            cur.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,priority,hint_terms)
                SELECT %s,%s,%s,%s WHERE
                    (SELECT count(*) FROM mobster_video_watch_job WHERE origin=%s)<2000
                    OR EXISTS(SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s)
                ON CONFLICT(watch_url) DO UPDATE SET priority=greatest(
                    mobster_video_watch_job.priority,excluded.priority),
                    hint_terms=coalesce(excluded.hint_terms,mobster_video_watch_job.hint_terms)
                WHERE mobster_video_watch_job.due<=now()
                RETURNING watch_url""", (url, origin, priority, terms or None, origin, url))
            if cur.fetchone():
                pending += 1
                if fingerprint:
                    cur.execute("""INSERT INTO mobster_video_validation(fingerprint,watch_url)
                        VALUES (%s,%s) ON CONFLICT DO NOTHING""", (fingerprint, url))
    return pending


def promote_discovery_hints(db, terms, fingerprint, *, discovery_landing=False):
    """Promote independently discovered pending URLs by submitted topic.

    A GIN shortlist is bounded and interleaved by origin; the existing
    enqueue path handles source permissions, deduplication and demand leases.
    No unverified title or URL is served by the search index.
    """
    if not terms:
        return 0
    with db.cursor() as cur:
        cur.execute("""WITH matched AS (
            SELECT j.watch_url,j.origin,j.priority,j.due
            FROM mobster_video_watch_job j
            JOIN mobster_video_crawl_source s USING(origin)
            WHERE s.enabled AND s.watch_allowed AND j.due<=now()
              AND j.hint_terms IS NOT NULL
              AND to_tsvector('simple',j.hint_terms) @@ plainto_tsquery('simple',%s)
              AND NOT EXISTS (
                SELECT 1 FROM mobster_video_search_document d
                JOIN mobster_video_search_safety_review r USING(canonical_key)
                WHERE d.watch_url=j.watch_url AND r.classification IN ('blocked','restricted'))
            ORDER BY j.due,j.watch_url LIMIT 128
        ), fair AS (
            SELECT *,row_number() OVER (PARTITION BY origin ORDER BY due,watch_url) AS pos
            FROM matched
        )
        SELECT watch_url FROM fair ORDER BY pos,due,watch_url LIMIT 24""",
                    (' '.join(terms[:24]),))
        urls = [url for url, in cur.fetchall()]
    return enqueue(db, urls, 2, fingerprint, metadata_evidence=True,
                   discovery_landing=discovery_landing)


def enqueue_indexed(db):
    """Backfill fresh crawler records fairly through the existing watch queue.

    Each approved origin contributes a bounded shortlist; prefer origins
    with less queued work. No metadata-only safety admission or new grants.
    """
    with db.cursor() as cur:
        cur.execute("""SELECT candidate.watch_url,s.origin,candidate.admission_kind
            FROM mobster_video_crawl_source s
            CROSS JOIN LATERAL (
                SELECT count(*) AS jobs FROM mobster_video_watch_job j
                WHERE j.origin=s.origin
            ) backlog
            CROSS JOIN LATERAL (
                SELECT d.watch_url,d.observed_at,d.canonical_key,d.admission_kind
                FROM mobster_video_search_document d
                WHERE d.domain=substring(s.origin from 9)
                  AND d.admission_kind IN ('primary_watch','legacy')
                  AND d.observed_at>=now()-interval '30 days'
                  AND NOT EXISTS (SELECT 1 FROM mobster_video_watch_job j
                                  WHERE j.watch_url=d.watch_url)
                ORDER BY d.observed_at DESC,d.canonical_key LIMIT 64
            ) candidate
            WHERE s.enabled AND s.watch_allowed AND backlog.jobs<2000
            ORDER BY backlog.jobs,
                row_number() OVER (PARTITION BY s.origin ORDER BY
                    candidate.observed_at DESC,candidate.canonical_key),
                s.editorial_ratings DESC,s.origin
            LIMIT 512""")
        rows = cur.fetchall()
    buckets = {}
    for url, origin, kind in rows:
        if target(url, metadata_evidence=kind=='primary_watch'):
            buckets.setdefault(origin, []).append(url)
    # Round-robin the filtered shortlists. Invalid hints must not consume
    # the queue's 24 URL budget, and small origins get a turn.
    urls = []
    for offset in range(64):
        for bucket in buckets.values():
            if offset < len(bucket):
                urls.append(bucket[offset])
                if len(urls) == 24:
                    return enqueue(db, urls, 1, metadata_evidence=True)
    return enqueue(db, urls, 1, metadata_evidence=True)


def claim(db):
    token = uuid.uuid4()
    with db.cursor() as cur:
        cur.execute("""SELECT j.watch_url,j.origin,j.failures FROM mobster_video_watch_job j
            JOIN mobster_video_crawl_source s USING(origin)
            WHERE s.enabled AND s.watch_allowed AND s.watch_after<=now()
              AND (s.lease_until IS NULL OR s.lease_until<=now())
              AND j.due<=now() AND (j.lease_until IS NULL OR j.lease_until<=now())
            ORDER BY j.due - j.priority*interval '30 minutes',j.watch_url
            LIMIT 1 FOR UPDATE OF s,j SKIP LOCKED""")
        job = cur.fetchone()
        if job is None:
            return None
        url, origin, failures = job
        cur.execute("""UPDATE mobster_video_watch_job SET lease_id=%s,
            lease_until=now()+interval '3 minutes' WHERE watch_url=%s""", (token, url))
        cur.execute("""UPDATE mobster_video_crawl_source
            SET watch_after=now()+interval '3 minutes' WHERE origin=%s""", (origin,))
    return url, origin, failures, token


def project(db, cur, url, origin, observation, trusted):
    key = identity(url)
    if observation is None:
        # Preserve operator audit records. A definitive withdrawal invalidates
        # even a current manual admission for this exact URL.
        cur.execute("""UPDATE mobster_video_search_document SET admission_kind='legacy',
            observed_at=clock_timestamp(),video_description=NULL WHERE canonical_key=%s AND watch_url=%s""", (key, url))
        return 'withdrawn'
    stamp = datetime.now(timezone.utc)
    o = observation
    if o.metadata_endpoint:
        # Same durable origin/job lease; publisher JSON is public metadata,
        # never a general-audience or editorial review. Save its provenance
        # and retain existing decisions exactly as the direct API path does.
        from .video_provider_admission import persist_public_watch
        persist_public_watch(db, (key, url, o.metadata_endpoint,
            urlsplit(url).hostname, o.title, o.thumbnail, o.duration,
            o.published, *(episode(o.title) or (None,None)), o.description))
        return 'review'
    cur.execute("""SELECT d.watch_url, d.title, d.thumbnail_url, d.duration_seconds,
            r.rating_origin, r.classification, r.expires_at>now()
        FROM mobster_video_search_document d
        LEFT JOIN mobster_video_search_safety_review r USING(canonical_key)
        WHERE d.canonical_key=%s FOR UPDATE OF d""", (key,))
    previous = cur.fetchone()
    # Don't invalidate unexpired human decisions by reobserving identical metadata.
    if previous and previous[:4] == (url, o.title, o.thumbnail, o.duration) and previous[4] is None and previous[6]:
        return 'review'
    import_snapshot(db, [(key, url, url, urlsplit(url).hostname, o.title,
                          o.thumbnail, o.duration, o.published, *(episode(o.title) or (None, None)),
                          o.description, stamp)])
    if trusted and o.rating:
        cur.execute("""INSERT INTO mobster_video_search_safety_review AS r
            (canonical_key,reviewed_observed_at,reviewed_watch_url,reviewed_title,
             reviewed_thumbnail_url,classification,review_source,expires_at,rating_origin,rating)
            SELECT canonical_key,observed_at,watch_url,title,thumbnail_url,
                'general','publisher-rating-v1',now()+interval '48 hours',%s,%s
            FROM mobster_video_search_document
            WHERE canonical_key=%s AND watch_url=%s AND observed_at=%s AND admission_kind='primary_watch'
            ON CONFLICT(canonical_key) DO UPDATE SET
                reviewed_observed_at=excluded.reviewed_observed_at,
                reviewed_watch_url=excluded.reviewed_watch_url,reviewed_title=excluded.reviewed_title,
                reviewed_thumbnail_url=excluded.reviewed_thumbnail_url,reviewed_at=now(),
                expires_at=excluded.expires_at,rating_origin=excluded.rating_origin,rating=excluded.rating
            WHERE r.rating_origin IS NOT NULL AND r.classification='general'
                AND r.reviewed_observed_at<=excluded.reviewed_observed_at""", (origin, o.rating, key, url, stamp))
        if cur.rowcount:
            return 'general'
    return 'review'


def finish(db, job, observation, delay, failed=False, *, page_delay=None):
    url, origin, failures, token = job
    with db.cursor() as cur:
        cur.execute("""SELECT s.editorial_ratings FROM mobster_video_watch_job j
            JOIN mobster_video_crawl_source s USING(origin)
            WHERE j.watch_url=%s AND j.origin=%s AND j.lease_id=%s
                AND j.lease_until>clock_timestamp() AND s.enabled AND s.watch_allowed
            FOR UPDATE OF s,j""", (url, origin, token))
        grant = cur.fetchone()
        if grant is None:
            return False
        if failed:
            failures = min(failures + 1, 10)
            delay = max(delay, min(86400, 60 * 2**failures))
            outcome, interval = 'retry', delay
        else:
            outcome = project(db, cur, url, origin, observation, grant[0])
            if observation:
                enqueue(db, observation.links, 0)
            interval = 86400 if observation else 604800
            failures = 0
        cur.execute("""UPDATE mobster_video_watch_job SET lease_id=NULL,lease_until=NULL,
            due=now()+%s*interval '1 second',priority=0,failures=%s,outcome=%s
            WHERE watch_url=%s""", (interval, failures, outcome, url))
        cur.execute("""UPDATE mobster_video_crawl_source
            SET watch_after=now()+%s*interval '1 second' WHERE origin=%s""", (delay if page_delay is None else page_delay, origin))
        if failed:
            cur.execute("""UPDATE mobster_video_demand SET state='partial'
                WHERE state='complete' AND fingerprint IN
                (SELECT fingerprint FROM mobster_video_validation WHERE watch_url=%s)""", (url,))
        cur.execute("DELETE FROM mobster_video_validation WHERE watch_url=%s", (url,))
        return True


def expand_demand_links(connect, job, error, *, public_metadata=False):
    """One bounded hop from a search landing page. Never project the parent."""
    from .video_crawl_runner import nominate_open_web, open_web_target
    from .video_open_web import hint_title
    with connect() as db:
        # Capture only active demand for a first-hop job. Finish fences the
        # lease and removes the parent's validation rows in this transaction.
        requests = db.execute("""SELECT v.fingerprint, d.generation, j.hint_terms
            FROM mobster_video_validation v JOIN mobster_video_demand d USING(fingerprint)
            JOIN mobster_video_watch_job j USING(watch_url)
            WHERE j.watch_url=%s AND j.priority=2 AND v.deadline>now()
              AND d.expires_at>now() ORDER BY v.fingerprint LIMIT 4""",(job[0],)).fetchall()
        exhausted = isinstance(error,(PermanentWatchMove,DiscoveryLanding))
        accepted = finish(db, job, None, error.delay if exhausted else 120,
                          failed=not exhausted, page_delay=error.delay)
    if not accepted or not requests:
        return accepted
    try:
        declarations = getattr(error,'metadata_links',set())
        hints = {url:hint_title(url, anchor=title) for url,title in error.links.items()
                 if open_web_target(url,metadata_evidence=url in declarations)}
        # Existing HTML exclusions may still have a registered metadata-only
        # publisher endpoint. Do not route those children to the HTML crawler.
        endpoint_hints = {url:hint_title(url,anchor=title) for url,title in error.links.items()
                          if public_metadata and target(url) and not open_web_target(url)}
        for key,generation,terms in requests:
            topic = set((terms or '').split())
            options = sorted(hints, key=lambda u:-len(topic.intersection(tokens(hints[u]))))[:6]
            if options:
                with connect() as db:
                    if not db.execute("""SELECT 1 FROM mobster_video_demand
                        WHERE fingerprint=%s AND generation=%s AND expires_at>now()
                        FOR UPDATE""",(key,generation)).fetchone():
                        continue
                    nominate_open_web(db, options, metadata_evidence=True)
                    count = enqueue(db, options, 1, key, metadata_evidence=True,hint_titles=hints)
                    logging.info('Landing page host=%s queued_children=%d',urlsplit(job[0]).hostname,count)
            if endpoint_hints:
                from .video_demand import verify_public_endpoints
                endpoint_options=sorted(endpoint_hints,
                    key=lambda u:-len(topic.intersection(tokens(endpoint_hints[u]))))[:3]
                count=verify_public_endpoints(connect,endpoint_options,key,generation)
                logging.info('Landing page host=%s verified_endpoint_children=%d',
                             urlsplit(job[0]).hostname,count)
    except Exception as exc:
        logging.warning('Landing page expansion deferred=%s',type(exc).__name__)
    return accepted


def run_one(connect, observer=observe, *, public_metadata=False):
    with connect() as db:
        job = claim(db)
    if not job:
        return False
    try:
        result, delay = (observer(*job[:2], public_metadata=True)
                         if public_metadata else observer(*job[:2]))
        with connect() as db:
            accepted = finish(db, job, result, delay)
    except InconclusiveWatch as error:
        return expand_demand_links(connect, job, error, public_metadata=public_metadata)
    except Exception as error:
        logging.info('Watch host=%s failure=%s status=%s', urlsplit(job[1]).hostname,
                     type(error).__name__, getattr(error, 'status', None))
        wait = 120
        if isinstance(error, PublisherHTTPError):
            retry = error.retry_after
            if retry:
                wait = int(retry) if retry.isdecimal() and len(retry) <= 8 else 86400
        with connect() as db:
            return finish(db, job, None, wait, failed=True)
    # Only links from a successfully committed, verified public watch page are
    # eligible. A separate transaction avoids cross-origin lock inversion.
    # Failure does not undo the original observation or reset its lease.
    if accepted and result and getattr(result, 'external_links', ()):
        try:
            from .video_crawl_runner import nominate_open_web, open_web_target
            from .video_open_web import hint_title
            hints = {url: hint_title(url, anchor=title) for url,title in result.external_links
                     if open_web_target(url)}
            with connect() as db:
                nominate_open_web(db, hints)
                enqueue(db, hints, 0, hint_titles=hints)
        except Exception as error:
            logging.warning('Cross-origin watch discovery deferred=%s', type(error).__name__)
    return accepted
