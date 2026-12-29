# Global video search implementation checkpoint

## December 29: Gemini architecture implementation, first verified increment

- Global discovery remains primary; no publisher-specific result quotas. The
  existing actual FreeSerp endpoint is freeserp.ai (not the unrelated .com
  rank tracker). SearXNG, Firecrawl and Internet Archive remain independent.
- Rotate eligible origins by the durable next-allowed timestamp within live
  priority/retry order. This is not a new deficit-counter scheduler. Set-based
  backlog/candidate nomination avoids repeated scans per origin. Production
  read-only EXPLAIN estimated the adapted query at ~9,794 cost units, versus
  ~7.5M for the preliminary correlated query (estimates, not elapsed time).
- Prioritize legacy documents as verification hints, never as immediately
  searchable proof. Preserve disabled origins, explicit denials, publisher
  pacing, retry deadlines and reviewed items. No migration or bulk promotion.
- Commons uses the official MediaWiki video catalogue API, a separate paced
  opt-in lane, with bounded metadata, no media downloads and independently
  validated File identities. Initial external request was temporarily busy;
  fixture tests are not proof of live coverage. Public provider notice must
  list Commons before activation. Roll back via
  MOBSTER_WIKIMEDIA_DISCOVERY_ENABLED=false (unless explicitly granted).
- Add explicit Indic aliases locally; do not send additional user phrases
  upstream. Preserve existing pre-page ranking and signed cursor contract.
  Reciprocal rank fusion across larger pools and durable keyset pagination
  remain follow-up evaluation items, not completed features.
- Optional authorized yt-dlp JSON metadata exports can be parsed offline with
  python -m mobster.video_tool_metadata <export.json> (dry run). Explicit
  --apply queues bounded public watch hints on a configured database; no
  stream URL, media, cookie, extractor invocation or direct admission.
  This complements the existing app extractor; it is not web-scale discovery.
- Per-provider received, matched, queued and admitted counts are logged without
  query content. Production quality needs actual first-page and refresh
  measurements, domain diversity and successful publisher verification,
  not just index size. In this change only the existing schema is used;
  existing public search wrapper and APK contract remain compatible.


### Live checkpoint and local capacity repair

Render deployment `dep-dcpg6tcs728c73c37ae0` became live at
00:50:08 UTC with a healthy and ready API. The web wrapper change has also
been deployed; no Android build or GitHub Actions dispatch was necessary.

A small sequential sample of four previously tested phrases returned:

| Query | Initial results | Refresh results | Initial latency (s) |
|---|---:|---:|---:|
| JavaScript promises Hindi tutorial | 1 | 2 | 2.75 |
| James Webb telescope documentary | 0 | 0 | 9.90 |
| Nanded historical places travel video | 0 | 0 | 9.41 |
| Brazilian street food documentary | 0 | 0 | 2.98 |

Prior sample: four empty initial and refreshed queries. These are repeat
observations, not a controlled cold-query experiment. Coverage remains poor
(3/4 empty), and initial latency regressed for two phrases. FreeSerp reported
profile fallback and its normal failure backoff took effect. The official
Commons metadata endpoint returned an application-level busy error in the
independent smoke; no retry loop was used. Neither provider can be counted
as a reliable source until live yield is measured.

The dispatcher had a separate confirmed code defect: it advanced the shared
provider budget before attempting to obtain a local network slot. If the slot
was unavailable, no outbound request took place but the provider stayed
unavailable to other searches. Refund only the exact unstarted reservation
when the provider is not in failure backoff. Compare the persisted deadline
to avoid overwriting a new reservation. Do not raise quotas, retry failed
requests or reduce actual upstream pacing. Two focused tests cover the
reservation token and a saturated local slot; PostgreSQL integration remains
skipped locally because Unix socket initialization is blocked.

This is an incremental coverage repair, not a web-scale index. Independently
measure broad providers' live yield, rank candidate fusion against a frozen
judgment set, and evaluate cursor alternatives before changing the API.

### Immediate follow-up: historical queue saturation and related-video recall

Production read-only measurements at 01:03 UTC exposed ten publisher origins
whose queue had precisely 2,000 historical rows despite each having fewer than
2,000 actual unfinished jobs. Across six saturated origins, all 26,059 legacy
documents without a watch job were blocked by the lifetime count. The queue
contained 34,959 rows (9,530 unfinished, 14,525 withdrawn, 10,904 review).

For a live public search only, allow new nominations when the actual unfinished
queue for the saturated origin has room. Preserve the existing 2,000 background
job limit, all existing permissions, withdrawal/review records, publisher
cooldowns and normal per-demand batch cap. A non-blocking transaction advisory
lock and 80,000-row shared headroom check guard this overflow; existing ordinary
background admission is unchanged. This is resource management, not result
filtering. Roll back via MOBSTER_PUBLIC_LIVE_QUEUE_OVERFLOW=false. No data was
deleted, no historical withdrawn records were revived automatically, and no
migration or quota increase at a publisher was needed. The read-only aggregate
selection plan took under 1 ms on an example pair of origins.

A second concrete issue: the PostgreSQL serving lane required a full title or
description match even though the ranker already supports related low-tier
videos. Add a bounded related-subject recall clause for ordinary queries with
at least two distinct subject tokens and exactly one generic modifier such as
documentary/travel/tourism. Keep every remaining subject concept; no related
fallback for numbered/episode/full or suggestion routes. Full title and
description matches rank before related results at the SQL page cut; the
related rank tier stays below 20 and cannot qualify as strong live evidence.
Production read-only execution returned two already-verified telescope talks
for "James Webb telescope documentary", previously empty. These are related
science videos, not asserted exact documentaries. The execution plan took
about 34 ms on one warm observation; not a service latency benchmark.

Provider feasibility: Tavily's documented keyless endpoint returned HTTP 429
with Retry-After 600 on the independent smoke; no retry or bypass. The existing
keyed adapter is separately guarded by current free-plan/credit/spending
validation and can be enabled explicitly via
MOBSTER_TAVILY_FREE_DISCOVERY_ENABLED after public disclosure (default false).
It never falls back to a paid or keyless request and retains one-hour pacing.
The Dailymotion public catalogue smoke returned HTTP 403, so no new transport
was activated. Marginalia's public key is for testing and noncommercial keys
require provider contact; not used for production without authorization.
See https://docs.tavily.com/documentation/keyless,
https://developers.dailymotion.com/v0/reference/perform-an-api-call, and
https://about.marginalia-search.com/article/api/.

Aggregate provider funnel logging now writes to Gunicorn's existing app
logger, with counts only and no submitted query, URL, credential or raw
provider response. Remaining issue: genuinely missing catalogue coverage
cannot be repaired by rankings alone. Evaluate source yield, latency and
diversity, not only count.

### Preserve overlapping submitted searches

The public dispatcher previously had two admission permits for two active
workers: a third submitted query was marked unavailable immediately, even
though the HTTP response could return cached results and the background
work could run later. Retain two active workers and allow four additional
queued demands in memory. Keep the original database fingerprint, bounded
90-second demand expiry, and provider/publisher pacing. Before reserving
provider work, confirm that the generation is still active; stale queued
queries never reach upstream services. An overflow beyond six outstanding
demands is still bounded. This changes no storage, query disclosure, APK
contract or actual parallel upstream request count.

### Live results and breadth-first sitemap scheduling

Deployment `dep-dcpgiuvlk1mc739tl5gg` became live at 01:15:55 UTC.
The subsequent four-query sequential public sample returned (initial /
refresh): Nanded historical places travel 0/1, James Webb telescope documentary
2/3 (related talks, low-tier not exact documentaries), Brazilian street food
documentary 0/0, JavaScript promises Hindi tutorial 2/2. All four submissions
were accepted as discovering; all results remained partial. The refreshed
success rate rose from one to three of four compared with the earlier sample,
but returned domains were still only YouTube and Internet Archive, and cold
initial latency ranged 2.88–7.19 seconds. This is not an independent
Google-scale benchmark. Firecrawl logged 12 hints and 11 queued, SearXNG
returned two batches of 30 and queued 19 + 23, and Archive directly verified
two records during this run. FreeSerp profile fallback, Tavily ValueError
(unconfirmed free-plan/provider response), and Commons ValueError remain.
No protected media or stream URLs were requested.

Of 1,071 enabled watch sources, 960 had no fresh verified primary record; 405
previously unfinished HTML origins were ready for the sitemap pass. The
initial 50 due-time-ordered candidates included 37 unvisited origins, and a
read-only candidate simulation with a finite 12-hour first-pass head start
included 50. Real query-demand and origin lease checks still apply.
Give never-completed sources that finite scheduling advantage, avoiding
permanent starvation of revisits. A genuinely empty, successful single-pass
sitemap crawl now waits 72 hours rather than 24, without touching source
permissions, watch jobs, publisher rate limits, or demand-based checks.
Failed, partial, useful, or multi-map passes retain current scheduling.
Disable the scheduling adjustment with MOBSTER_SITEMAP_BREADTH_SCHEDULER=false.
Never claim newly prioritized origins are verified videos; they still require
publisher evidence. Provider errors are bucketed into fixed safe labels.

### Final live sample and delayed web results

Deployment `dep-dcpglat9fdbs73bosmm0` became live at 01:21:01 UTC,
with healthy readiness dependencies. A fresh Brazilian street food
documentary query was initially empty and returned a verified Dailymotion
result on the bounded refresh. James Webb refreshed to four related talks,
and Nanded retained its one result; the JavaScript Hindi sample had two.
The four selected test phrases therefore all produced at least one result
over the observed windows, spanning three publisher domains. These results
are not a random or controlled benchmark, do not establish full global
coverage, and were still partial. Initial Brazilian search took 8.56 s.

Because some results arrive after the four early web polls, allow at most
one additional read-only first-page refresh for a still-pending query,
honoring a valid server delay or checking near 50 s, with a 120 s maximum
automatic horizon. The existing DOM cards, cursor, focus, cancellation,
and provider-dispatch-free refresh contract remain unchanged. The
360px/1280px local Chromium fixture fast-forwarded the clock and verified
that an empty partial result receives its one late match and sends no
further automatic requests. Cache-busted JavaScript is deployed without
an APK or backend rebuild.
