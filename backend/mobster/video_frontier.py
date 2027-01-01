"""Transactional watch-page queue shared by API processes and sitemap imports."""
from datetime import datetime, timezone
from hashlib import sha256
import uuid
import logging
import os
from urllib.parse import urlsplit

from .crawled_video_snapshot import import_snapshot
from .video_search import episode, identity, tokens
from .video_sitemap_crawler import PublisherHTTPError
from .video_watch import DiscoveryLanding, InconclusiveWatch, PermanentWatchMove, Observation, landing_target, observe, target
from .video_discovery_urls import metadata_only_origin, html_origin_predicate


_publisher_log = logging.getLogger(__name__+'.publisher')


def publisher_failure(error):
    """Report only local categories. Publisher responses can contain private URLs."""
    if type(error) is ValueError:
        return {'publisher response too large':'body_limit',
                'unsupported HTTP encoding':'encoding',
                'non-public publisher address':'address',
                'invalid robots':'robots_format',
                'not robots text':'robots_format',
                'malformed robots escape':'robots_format',
                'unsupported robots rule':'robots_format',
                'unsupported crawl delay':'robots_delay'}.get(str(error),'invalid')
    return type(error).__name__


def available_web_hints(db, hints):
    """Refill unusable places from this response before ranking crawl candidates.

    This read is advisory. Enqueue still checks permissions and due times
    under lock. Metadata-only jobs can attach to demand while deferred.
    """
    choices = [*hints, *hints.alternatives]
    urls = [hit['url'] for hit in choices]
    origins = ['https://' + urlsplit(url).hostname for url in urls]
    # Keep the deferred-job exception in sync with enqueue below.
    status = dict(db.execute(f"""SELECT c.url, CASE
            WHEN NOT s.enabled OR NOT s.watch_allowed
              OR (j.due > statement_timestamp() AND
                  (({html_origin_predicate('s.origin')}) OR coalesce(j.outcome,'retry')<>'retry'))
                THEN 'blocked'
            WHEN j.watch_url IS NOT NULL THEN 'queued'
        END
        FROM unnest(%s::text[], %s::text[]) AS c(url,origin)
        LEFT JOIN mobster_video_crawl_source s ON s.origin=c.origin
        LEFT JOIN mobster_video_watch_job j ON j.watch_url=c.url""", (urls, origins)))
    eligible = [hit for hit in choices if status.get(hit['url'])!='blocked']
    # Preserve the initial shortlist. A direct-watch flood used to consume
    # every remaining slot even when the response contained entirely new
    # publishers. Give unqueued, distinct-host candidates a first turn;
    # later submissions recover the direct backlog, without increasing
    # the same 24-job limit or requesting another upstream page.
    selected = eligible[:len(hints)]
    remaining = eligible[len(hints):]
    represented = {r['domain'].removeprefix('www.') for r in selected}
    chosen = {r['url'] for r in selected}
    def add(hit):
        if len(selected) >= 24 or hit['url'] in chosen:
            return
        selected.append(hit)
        chosen.add(hit['url'])
        represented.add(hit['domain'].removeprefix('www.'))
    direct = [hit for hit in remaining if target(hit['url'])]
    ordinary = [hit for hit in remaining if not metadata_only_origin(hit['url'])
                and (hit.get('_web_page_hint') or hit.get('_landing_page_hint'))]
    # Within each evidence class, keep provider order. First give unqueued
    # hosts a check, then fill with every available unqueued direct page.
    for hit in direct + ordinary:
        if (status.get(hit['url']) != 'queued' and
                hit['domain'].removeprefix('www.') not in represented):
            add(hit)
    for hit in direct:
        if status.get(hit['url']) != 'queued':
            add(hit)
    # An ordinary page is only a hint. It needs normal publisher-side
    # evidence; rotate across new hosts before revisiting existing jobs.
    for hit in sorted(ordinary, key=lambda r: status.get(r['url'])=='queued'):
        if hit['domain'].removeprefix('www.') not in represented:
            add(hit)
    for hit in direct:
        add(hit)
    return selected if selected != hints else hints


# Historical rows retain review/withdrawal decisions. The existing 2,000
# per-origin cap remains for background jobs; a live public demand can
# nominate new work when the actual unfinished queue has room. This
# narrowly bounded overflow does not grow the publisher's request rate.
_PUBLIC_LIVE_OVERFLOW_MAX_ROWS = 80000
_PUBLIC_LIVE_OVERFLOW_LOCK = 690720029145
_ORIGIN_JOB_CAP = 2000


def public_live_headroom(cur, origins):
    """Return per-origin additional pending capacity and shared row headroom.

    Caller holds the corresponding origin locks. Only saturated origins
    need the shared overflow lock; do not wait on it or modify old records.
    Background growth still follows its existing per-origin bounds.
    """
    if not origins:
        return {}, 0
    cur.execute("""SELECT origin,count(*) FILTER (WHERE outcome IS NULL OR outcome='retry')
        FROM mobster_video_watch_job WHERE origin=ANY(%s)
        GROUP BY origin HAVING count(*)>=2000
            AND count(*) FILTER (WHERE outcome IS NULL OR outcome='retry')<2000""",
                (sorted(origins),))
    limits = {origin: _ORIGIN_JOB_CAP - active for origin, active in cur.fetchall()}
    if not limits:
        return {}, 0
    cur.execute("SELECT pg_try_advisory_xact_lock(%s)", (_PUBLIC_LIVE_OVERFLOW_LOCK,))
    if not cur.fetchone()[0]:
        return {}, 0
    cur.execute("SELECT greatest(0,%s-count(*)) FROM mobster_video_watch_job",
                (_PUBLIC_LIVE_OVERFLOW_MAX_ROWS,))
    return limits, min(30, int(cur.fetchone()[0]))


def enqueue(db, urls, priority, fingerprint=None, *, metadata_evidence=False, hint_titles=None,
            discovery_landing=False, deferred_metadata=(), public_results=False,
            live_expansion=False):
    pending = already_fresh = 0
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
        # Two public engine pages can contain 20 + 10 video identities.
        # Keep other callers on their established page size.
        limit = 30 if public_results and fingerprint and priority == 2 else 24
        selected = [url for url in candidates
                    if "https://" + urlsplit(url).hostname in permitted][:limit]
        # A fresh public API observation can also arrive as a link, a
        # catalogue hint or a backfill in this very scan. Give it the same
        # revisit as a completed watch job. Never postpone an existing job,
        # extend the source observation or change an explicit withdrawal.
        cur.execute("""SELECT watch_url,observed_at+interval '1 day'
            FROM mobster_public_video_search_document
            WHERE canonical_key=ANY(%s) AND watch_url=ANY(%s)
                AND publisher_sitemap<>watch_url
                AND observed_at>now()-interval '1 day' AND observed_at<=clock_timestamp()""",
            ([identity(u) for u in selected],selected))
        observed=dict(cur.fetchall())
        primary_origins=set()
        # A retained title, a crawl hint and a new web lookup can all name
        # the same metadata publisher. Share its lead across all three.
        # Only explicit deferred nominations may link a job on backoff.
        metadata_leads = ({url for url in selected if metadata_only_origin(url)}
                          if fingerprint and priority == 2 else set())
        if metadata_leads:
            # Keep at most one leading nomination per demand and origin
            # ahead of the remaining batch, even after the short poll
            # window ends. Do not extend a demand or advance a cooldown.
            cur.execute("""SELECT DISTINCT j.origin FROM mobster_video_validation v
                JOIN mobster_video_watch_job j USING(watch_url)
                WHERE v.fingerprint=%s AND j.priority=2 AND j.origin=ANY(%s)""",
                (fingerprint,origins))
            primary_origins.update(r[0] for r in cur.fetchall())
        overflow, headroom = ({}, 0)
        if (live_expansion and priority == 2 and fingerprint and
                os.getenv('MOBSTER_PUBLIC_LIVE_QUEUE_OVERFLOW','true').lower()=='true'):
            overflow, headroom = public_live_headroom(cur, permitted)
        for url in selected:
            origin = "https://" + urlsplit(url).hostname
            if origin not in permitted:
                continue
            # Discovery-only terms never become a search document. The live
            # watch observer must independently establish primary video evidence.
            title = (hint_titles or {}).get(url)
            terms = ' '.join(tokens(title[:300])[:48])[:300] if isinstance(title, str) else None
            if url in observed:
                cur.execute("""INSERT INTO mobster_video_watch_job
                        (watch_url,origin,priority,hint_terms,due,outcome)
                    SELECT %s,%s,0,%s,%s,'review' WHERE
                        (SELECT count(*) FROM mobster_video_watch_job WHERE origin=%s)<2000
                    ON CONFLICT(watch_url) DO NOTHING""",(url,origin,terms or None,observed[url],origin))
                if cur.rowcount:
                    # No demand lease for a document already available to search.
                    already_fresh += 1
                    continue
            # now() is identical for the entire transaction. Use each
            # statement's arrival time to keep the ranker's nomination order
            # within a batch instead of sorting tied videos by opaque URL.
            # Never move an existing due time, including a publisher backoff.
            retain_deferred = url in deferred_metadata
            weight = 1 if url in metadata_leads and origin in primary_origins else priority
            use_overflow = (headroom > 0 and overflow.get(origin,0)>0 and url not in observed)
            if use_overflow:
                # Count attempts conservatively, including existing jobs. An
                # ineligible candidate cannot consume more than this batch.
                headroom -= 1
                overflow[origin] -= 1
            cur.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,priority,hint_terms,due)
                SELECT %s,%s,%s,%s,statement_timestamp() WHERE
                    (SELECT count(*) FROM mobster_video_watch_job WHERE origin=%s)<2000
                    OR %s OR EXISTS(SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s)
                ON CONFLICT(watch_url) DO UPDATE SET priority=greatest(
                    mobster_video_watch_job.priority,excluded.priority),
                    hint_terms=CASE
                        WHEN excluded.priority=0 OR excluded.priority<mobster_video_watch_job.priority
                            THEN coalesce(mobster_video_watch_job.hint_terms,excluded.hint_terms)
                        ELSE coalesce(excluded.hint_terms,mobster_video_watch_job.hint_terms)
                    END
                WHERE mobster_video_watch_job.due<=statement_timestamp() OR
                    (%s AND (mobster_video_watch_job.outcome IS NULL
                             OR mobster_video_watch_job.outcome='retry'))
                RETURNING watch_url""", (url, origin, weight, terms or None, origin, use_overflow, url,
                                          retain_deferred))
            if cur.fetchone():
                pending += 1
                if fingerprint:
                    if url in metadata_leads and weight == 2:
                        primary_origins.add(origin)
                    cur.execute("""INSERT INTO mobster_video_validation(fingerprint,watch_url)
                        VALUES (%s,%s) ON CONFLICT DO NOTHING""", (fingerprint, url))
    if fingerprint and priority == 2:
        logging.getLogger('gunicorn.error').info(
            'Video nomination candidates=%d allowed=%d selected=%d fresh=%d queued=%d deferred_or_full=%d',
            len(candidates), len([u for u in candidates
                if "https://" + urlsplit(u).hostname in permitted]), len(selected),
            already_fresh, pending, len(selected) - already_fresh - pending)
    return pending


def nominate_metadata_only(db, urls):
    """Persist trusted public watch hints, not an HTML or editorial grant.

    The existing integration-policy origin gate excludes these rows from
    sitemap and strict HTML work. The leased worker must independently
    resolve a current official same-origin JSON endpoint before any publisher
    request. Existing explicitly disabled origins are never re-enabled.
    Nothing here stores the user's query or a player/endpoint URL.
    """
    candidates=list(dict.fromkeys(u for u in urls
                    if target(u) and metadata_only_origin(u)))[:24]
    origins=sorted({'https://'+urlsplit(u).hostname for u in candidates})
    if not origins:
        return []
    with db.cursor() as cur:
        cur.execute("""INSERT INTO mobster_video_crawl_source
            (origin,enabled,watch_allowed,editorial_ratings,discovery_source)
            SELECT origin,true,true,false,'open-web'
            FROM unnest(%s::text[]) AS t(origin) ORDER BY origin
            ON CONFLICT(origin) DO NOTHING""",(origins,))
    return candidates


def enqueue_metadata_only(db, urls, priority, fingerprint=None, *, hint_titles=None):
    candidates=nominate_metadata_only(db,urls)
    return enqueue(db,candidates,priority,fingerprint,hint_titles=hint_titles,
                   deferred_metadata=candidates)


def watch_origin_gate(public_metadata):
    """Use the worker's origin policy before limiting either demand shortlist."""
    return '' if public_metadata else ' AND '+html_origin_predicate('s.origin')


def promote_discovery_hints(db, terms, fingerprint, *, public_metadata=False):
    """Promote independently discovered pending URLs by submitted topic.

    A GIN shortlist is bounded and interleaved by origin; the existing
    enqueue path handles source permissions, deduplication and demand leases.
    No unverified title or URL is served by the search index.
    """
    if not terms:
        return 0
    from .video_index import demand_predicate
    predicate, params = demand_predicate(terms)
    with db.cursor() as cur:
        # A global due-time LIMIT before partitioning can fill the entire
        # shortlist with a single busy publisher. Rank GIN matches within
        # each origin first, then cap the interleaved rows sent to enqueue.
        # Skip only this demand's existing links. Retained titles can
        # already have used their turn before independent hint promotion.
        # Enqueue URL checks and its 24-job limit still apply, as does the caller's
        # 750 ms transaction-local statement timeout.
        cur.execute(f"""WITH matched AS (
            SELECT j.watch_url,j.due,
                greatest(s.watch_after,s.lease_until,j.lease_until)>statement_timestamp() AS delayed,
                row_number() OVER (PARTITION BY j.origin ORDER BY
                    coalesce(j.lease_until>statement_timestamp(),false),j.due,j.watch_url) AS pos
            FROM mobster_video_watch_job j
            JOIN mobster_video_crawl_source s USING(origin)
            WHERE s.enabled AND s.watch_allowed {watch_origin_gate(public_metadata)}
              AND j.due<=statement_timestamp()
              AND j.hint_terms IS NOT NULL
              AND to_tsvector('simple',j.hint_terms) @@ ({predicate})
              AND NOT EXISTS (SELECT 1 FROM mobster_video_validation v
                              WHERE v.fingerprint=%s AND v.watch_url=j.watch_url)
              AND NOT EXISTS (
                SELECT 1 FROM mobster_video_search_document d
                JOIN mobster_video_search_safety_review r USING(canonical_key)
                WHERE d.watch_url=j.watch_url AND r.classification IN ('blocked','restricted'))
        )
        SELECT watch_url FROM matched WHERE pos<=128 ORDER BY pos,delayed,due,watch_url LIMIT 128""",
                    (*params, fingerprint))
        urls = [url for url, in cur.fetchall()]
    return enqueue(db, urls, 2, fingerprint, metadata_evidence=True,
                   discovery_landing=public_metadata)


def enqueue_indexed(db, *, public_metadata=False):
    """Backfill fresh crawler records fairly through the existing watch queue.

    Each approved origin contributes a bounded shortlist; prefer origins
    with less queued work. No metadata-only safety admission or new grants.
    """
    with db.cursor() as cur:
        # Aggregate queued work once instead of scanning the same table
        # per origin. Join the document corpus once as well; a LATERAL
        # scan per 1,000 origins grows prohibitively as the corpus grows.
        cur.execute("""WITH backlog AS (
                SELECT origin,count(*) AS jobs FROM mobster_video_watch_job GROUP BY origin
            ), candidates AS (
                SELECT d.watch_url,s.origin,d.admission_kind,coalesce(b.jobs,0) AS jobs,
                    row_number() OVER (PARTITION BY s.origin ORDER BY
                        (d.admission_kind='legacy') DESC,d.observed_at DESC,d.canonical_key) AS pos
                FROM mobster_video_search_document d
                JOIN mobster_video_crawl_source s ON s.origin='https://'||d.domain
                LEFT JOIN backlog b ON b.origin=s.origin
                WHERE s.enabled AND s.watch_allowed AND coalesce(b.jobs,0)<2000
                  AND d.admission_kind IN ('primary_watch','legacy')
                  AND (d.observed_at>=now()-interval '30 days'
                       OR (%s AND d.admission_kind='legacy'))
                  AND NOT EXISTS (SELECT 1 FROM mobster_video_watch_job j
                                  WHERE j.watch_url=d.watch_url)
                  AND NOT EXISTS (SELECT 1 FROM mobster_video_search_safety_review r
                                  WHERE r.canonical_key=d.canonical_key
                                    AND r.classification IN ('blocked','restricted'))
            )
            SELECT watch_url,origin,admission_kind FROM candidates
            WHERE pos<=64 ORDER BY pos,jobs,origin,watch_url LIMIT 512""", (public_metadata,))
        rows = cur.fetchall()
    buckets = {}
    for url, origin, kind in rows:
        if target(url, metadata_evidence=kind=='primary_watch' or public_metadata):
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


def pending_metadata_fallback():
    """SQL shared by the worker and refresh, scoped to the joined demand.

    A landing page can be the only way to discover a watch link. Its
    priority-one job may outlive the poll window. Include the moment the
    slot becomes ready, until the worker claims it or the demand expires.
    No background jobs, failed attempts or HTML revisits.
    """
    return f"""(j.priority=1 AND j.outcome IS NULL AND j.lease_id IS NULL
        AND NOT ({html_origin_predicate('s.origin')})
        AND greatest(j.due,s.watch_after,s.lease_until)<d.expires_at)"""


def pending_public_fallback():
    """Untried query-linked publisher work within the live demand window.

    Includes HTML and metadata-only jobs with real publisher waits intact.
    Never promotes failures, background rows, leased work or expired demand.
    """
    return """(j.priority>0 AND j.outcome IS NULL AND j.lease_id IS NULL
        AND greatest(j.due,s.watch_after,s.lease_until)<d.expires_at)"""


def validation_delay(db, maximum, *, public_metadata=False):
    """Wake at the first eligible demand job, never move a lease or cooldown."""
    gate = watch_origin_gate(public_metadata)
    fallback = ' OR '+pending_public_fallback() if public_metadata else ''
    # The job survives the short demand TTL. If the dispatcher goes idle
    # after that TTL, still wake for a leading metadata job when its real
    # host reservation ends. No release of a lease or extension of demand.
    deferred = f"""UNION ALL
            SELECT greatest(j.due,j.lease_until,s.watch_after,s.lease_until)
            FROM mobster_video_crawl_source s
            JOIN mobster_video_watch_job j USING(origin)
            WHERE NOT ({html_origin_predicate('s.origin')})
              AND s.enabled AND s.watch_allowed AND s.watch_after>now()
              AND s.watch_after<=now()+interval '60 seconds'
              AND j.priority=2 AND j.outcome IS NULL""" if public_metadata else ''
    with db.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout='250ms'")
        cur.execute(f"""SELECT extract(epoch FROM min(eligible)-now()) FROM (
            SELECT greatest(j.due,j.lease_until,s.watch_after,s.lease_until) AS eligible
            FROM mobster_video_validation v
            JOIN mobster_video_demand d USING(fingerprint)
            JOIN mobster_video_watch_job j USING(watch_url)
            JOIN mobster_video_crawl_source s USING(origin)
            WHERE (v.deadline>now(){fallback}) AND d.expires_at>now()
              AND s.enabled AND s.watch_allowed {gate}
            {deferred}) AS pending""")
        seconds = cur.fetchone()[0]
    # A lock held by another transaction can briefly leave ready work
    # unclaimable. Keep idle retries bounded even when that happens.
    return maximum if seconds is None else min(maximum, max(1, float(seconds)))


def claim(db, *, public_metadata=False):
    token = uuid.uuid4()
    with db.cursor() as cur:
        html_gate = watch_origin_gate(public_metadata)
        # A cross-instance origin rotation using the persisted next-allowed
        # timestamp. Preserve demand priority and retry order; at equal
        # priority a recently serviced host cannot monopolize the queue merely
        # because its backlog is older. No extra query, quota or schema.
        fair_order = "s.watch_after ASC," if (public_metadata and
            os.getenv("MOBSTER_FAIR_WATCH_SCHEDULER", "true").lower() == "true") else ""
        # After the short client polling deadline, keep all untried public
        # candidates eligible until their real demand expires. The former
        # metadata-only exception buried HTML verification in old backfill.
        deferred_public_gate = (' ' if public_metadata else
                                f"AND NOT ({html_origin_predicate('s.origin')})")
        cur.execute(f"""SELECT j.watch_url,j.origin,j.failures FROM mobster_video_watch_job j
            JOIN mobster_video_crawl_source s USING(origin)
            LEFT JOIN (
                SELECT v.watch_url, bool_or(v.deadline>now()) AS polling
                FROM mobster_video_validation v
                JOIN mobster_video_demand d USING(fingerprint)
                WHERE d.expires_at>now()
                GROUP BY v.watch_url
            ) live ON live.watch_url=j.watch_url
            WHERE s.enabled AND s.watch_allowed AND s.watch_after<=now()
              {html_gate}
              AND (s.lease_until IS NULL OR s.lease_until<=now())
              AND j.due<=statement_timestamp() AND (j.lease_until IS NULL OR j.lease_until<=now())
            -- A fixed time bonus loses to hours of backfill. Within live
            -- demand, direct jobs outrank children and polling wins ties.
            -- Only untried active public jobs keep a turn past the poll window.
            ORDER BY CASE
                WHEN live.polling THEN 2*j.priority
                WHEN live.polling IS FALSE AND j.priority>0 AND j.outcome IS NULL
                    {deferred_public_gate} THEN 2*j.priority-1
                ELSE 0 END DESC,
              -- Repeated submissions often bring back a whole batch of
              -- failed sites. Try new leads before those retries at the
              -- same live priority. Never bypass the source or job waits.
              CASE WHEN live.polling AND j.outcome='retry' THEN 1 ELSE 0 END,
              {fair_order}
              j.due - j.priority*interval '30 minutes',
              j.watch_url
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


def revisit_interval(cur, url, observation):
    """Compare verified metadata before projection. Leave host limits intact."""
    if not observation:
        return 7 * 86400
    cur.execute("""SELECT title,thumbnail_url,duration_seconds,video_description,admission_kind
        FROM mobster_video_search_document WHERE canonical_key=%s AND watch_url=%s
        FOR UPDATE""", (identity(url), url))
    prior = cur.fetchone()
    if prior and prior != (observation.title, observation.thumbnail, observation.duration,
                            observation.description, 'primary_watch'):
        return 6 * 3600
    # Count independent active lookups, never users, repeat polls or expired work.
    cur.execute("""SELECT 1 FROM mobster_video_validation v
        JOIN mobster_video_demand d USING(fingerprint)
        WHERE v.watch_url=%s AND v.deadline>now() AND d.expires_at>now()
        LIMIT 1 OFFSET 1""",(url,))
    if cur.fetchone():
        return 12 * 3600
    return 86400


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
            interval = revisit_interval(cur, url, observation)
            outcome = project(db, cur, url, origin, observation, grant[0])
            if observation:
                # Keep the existing eight-link bound and exact allowed URLs.
                # Empty labels must not replace a stronger nomination.
                enqueue(db, observation.links, 0, hint_titles=dict(observation.link_titles))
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


def landing_shortlist(hints, topic, declarations, limit):
    """Order by topic overlap, then share equal matches across publishers."""
    matches = {url:len(topic.intersection(tokens(title))) for url,title in hints.items()}
    ordered = sorted(hints,key=lambda url:(-matches[url],url not in declarations))
    turns = {}
    positions = {}
    for url in ordered:
        host = urlsplit(url).hostname.removeprefix('www.')
        positions[url] = turns.get(host,0)
        turns[host] = positions[url]+1
    return sorted(ordered,key=lambda url:(-matches[url],positions[url]))[:limit]


def expand_demand_links(connect, job, error, *, public_metadata=False):
    """Retain first-hop children for active demand and public permanent moves.

    The 20-second client deadline does not expire the 90-second reservation.
    A permanent publisher move is also a durable background nomination when
    no live demand remains. It never restores expired query associations.
    """
    from .video_crawl_runner import nominate_open_web, open_web_target
    from .video_snapshot_hints import hint_title
    declarations = getattr(error,'metadata_links',set())
    hints = {url:hint_title(url, anchor=title) for url,title in error.links.items()
             if open_web_target(url,metadata_evidence=url in declarations)}
    endpoint_hints = {url:hint_title(url,anchor=title) for url,title in error.links.items()
                      if public_metadata and target(url) and metadata_only_origin(url)}
    declared_endpoints = declarations.intersection(endpoint_hints)
    try:
        with connect() as db:
            requests = db.execute("""SELECT v.fingerprint, d.generation, j.hint_terms
                FROM mobster_video_validation v JOIN mobster_video_demand d USING(fingerprint)
                JOIN mobster_video_watch_job j USING(watch_url)
                WHERE j.watch_url=%s AND j.priority=2
                  AND (v.deadline>now() OR %s)
                  AND d.expires_at>now() ORDER BY v.fingerprint LIMIT 4""",
                (job[0],public_metadata)).fetchall()
            batches=[]
            related={job[1]}
            # Lock demand rows before origin rows, matching the dispatcher.
            for key,generation,terms in requests:
                if not db.execute("""SELECT 1 FROM mobster_video_demand
                    WHERE fingerprint=%s AND generation=%s AND expires_at>now()
                    FOR UPDATE""",(key,generation)).fetchone():
                    continue
                topic=set((terms or '').split())
                options=landing_shortlist(hints,topic,declarations,6)
                endpoint_options=landing_shortlist(endpoint_hints,topic,declarations,3)
                batches.append((key,options,endpoint_options,terms))
                related.update('https://'+urlsplit(u).hostname
                               for u in options+endpoint_options)
            # A permanent 301/308 observed by the robots-aware public
            # transport is lost if the parent is retired after a restart or
            # demand expiry. Preserve that destination as *one background
            # hint*, never as evidence, a redirect fetch, or a renewed demand.
            # Ordinary inconclusive/landing pages keep their existing limits.
            moved = []
            if public_metadata and not batches and isinstance(error, PermanentWatchMove):
                moved = [url for url in hints if url != job[0] and url in declarations][:1]
                related.update('https://'+urlsplit(url).hostname for url in moved)
            # Existing origin locks use one deterministic order. If a concurrent
            # nomination causes a transaction conflict, rollback also retains
            # the parent's leased work for retry; no link is silently lost.
            db.execute("""SELECT origin FROM mobster_video_crawl_source
                WHERE origin=ANY(%s) ORDER BY origin FOR UPDATE""",(sorted(related),)).fetchall()
            exhausted=isinstance(error,(PermanentWatchMove,DiscoveryLanding))
            if not finish(db,job,None,error.delay if exhausted else 120,
                          failed=not exhausted,page_delay=error.delay):
                return False
            if moved:
                nominate_open_web(db, moved, metadata_evidence=True)
                count = enqueue(db, moved, 0, metadata_evidence=True, hint_titles=hints)
                _publisher_log.info('Public permanent moves queued=%d', count)
            for key,options,endpoint_options,terms in batches:
                if options:
                    nominate_open_web(db,options,metadata_evidence=True)
                    count=enqueue(db,options,1,key,metadata_evidence=True,hint_titles=hints)
                    logging.info('Landing page host=%s queued_children=%d',urlsplit(job[0]).hostname,count)
                if endpoint_options:
                    # The one embedded video can omit the creator's name.
                    # Keep public page terms for queue rediscovery only.
                    # Never copy the query or use these terms as evidence.
                    labels=endpoint_hints
                    if terms and len(declared_endpoints)==1:
                        child=next(iter(declared_endpoints))
                        labels={**endpoint_hints,child:terms[:150]+' '+(endpoint_hints[child] or '')[:149]}
                    count=enqueue_metadata_only(db,endpoint_options,1,key,hint_titles=labels)
                    logging.info('Landing page host=%s queued_metadata_children=%d',
                                 urlsplit(job[0]).hostname,count)
            return True
    except Exception as exc:
        logging.warning('Landing page expansion rolled back=%s',type(exc).__name__)
        return False


def run_metadata_job(connect, job):
    """One leased durable job; same 90-second cross-instance publisher budget."""
    from .video_demand import Provider, reserve
    from .video_provider_admission import (publisher_video_registry, video_endpoint,
                                           verify_video_response, MetadataWithdrawn)
    url,origin,_,token=job
    host=urlsplit(url).hostname
    endpoint=video_endpoint(url,publisher_video_registry())
    if not endpoint:
        # Registry unavailable or no current official endpoint. Never fall
        # back to HTML; retain the job for later registry refresh.
        with connect() as db:
            return finish(db,job,None,120,failed=True)
    budget='oembed:'+sha256(host.encode()).hexdigest()
    with connect() as db:
        # Recheck the active lease and explicit grant before any publisher
        # request. No query-generation dependency once the durable job exists.
        if not db.execute("""SELECT 1 FROM mobster_video_watch_job j
            JOIN mobster_video_crawl_source s USING(origin)
            WHERE j.watch_url=%s AND j.origin=%s AND j.lease_id=%s
              AND j.lease_until>clock_timestamp() AND s.enabled AND s.watch_allowed
            FOR UPDATE OF s,j""",(url,origin,token)).fetchone():
            return False
        if not reserve(db,Provider(budget,lambda _:(),90)):
            ready=db.execute("SELECT next_at FROM mobster_video_provider_budget WHERE provider=%s",
                             (budget,)).fetchone()[0]
            # Release the lease without incrementing failures, deleting query
            # association, resetting priority or shortening the budget.
            db.execute("""UPDATE mobster_video_watch_job
                SET lease_id=NULL,lease_until=NULL,due=greatest(due,%s,now()+interval '1 second')
                WHERE watch_url=%s""",(ready,url))
            db.execute("""UPDATE mobster_video_crawl_source
                SET watch_after=greatest(%s,now()+interval '1 second') WHERE origin=%s""",(ready,origin))
            logging.info('Metadata job host=%s deferred_on_publisher_budget',host)
            return True
    try:
        record=verify_video_response(url,endpoint,withdrawal_errors=True)
    except MetadataWithdrawn:
        with connect() as db:
            return finish(db,job,None,90)
    except PublisherHTTPError as exc:
        if exc.status in (401,403,404,410,451):
            with connect() as db:
                return finish(db,job,None,90)
        raise
    if not record:
        with connect() as db:
            return finish(db,job,None,120,failed=True)
    observation=Observation(record[4],record[5],record[6],None,(),record[7],
                            metadata_endpoint=endpoint,
                            description=record[10] if len(record)>10 else None)
    with connect() as db:
        accepted=finish(db,job,observation,90)
    logging.info('Metadata job host=%s verified=%s',host,accepted)
    return accepted


def run_one(connect, observer=observe, *, public_metadata=False):
    with connect() as db:
        job = claim(db,public_metadata=public_metadata)
    if not job:
        return False
    host=urlsplit(job[1]).hostname
    _publisher_log.debug('Publisher claim host=%s metadata=%s',host,metadata_only_origin(job[0]))
    try:
        if metadata_only_origin(job[0]):
            # claim() filters these jobs in strict mode. Even if a caller
            # changes, no metadata-only origin can go through the HTML observer.
            if not public_metadata:
                return False
            return run_metadata_job(connect,job)
        result, delay = (observer(*job[:2], public_metadata=True)
                         if public_metadata else observer(*job[:2]))
        with connect() as db:
            accepted = finish(db, job, result, delay)
        if accepted:
            _publisher_log.debug('Publisher host=%s outcome=%s',host,
                                 'observed' if result else 'withdrawn')
    except InconclusiveWatch as error:
        committed = expand_demand_links(connect, job, error, public_metadata=public_metadata)
        if committed:
            _publisher_log.debug('Publisher host=%s outcome=%s',host,type(error).__name__)
        return committed
    except Exception as error:
        logging.info('Watch host=%s failure=%s status=%s',host,publisher_failure(error),
                     error.status if isinstance(error,PublisherHTTPError) else None)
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
            from .video_snapshot_hints import hint_title
            hints = {url: hint_title(url, anchor=title) for url,title in result.external_links
                     if open_web_target(url)}
            metadata_hints = {url:hint_title(url,anchor=title) for url,title in result.external_links
                              if public_metadata and target(url) and metadata_only_origin(url)}
            with connect() as db:
                nominate_open_web(db, hints)
                enqueue(db, hints, 0, hint_titles=hints)
                enqueue_metadata_only(db,metadata_hints,0,hint_titles=metadata_hints)
        except Exception as error:
            logging.warning('Cross-origin watch discovery deferred=%s', type(error).__name__)
    return accepted
