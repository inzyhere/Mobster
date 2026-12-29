# Mobster global video search roadmap

## Search priority from December 28, 2026

Global discovery is primary. Mobster's index accelerates repeat searches,
supports opt-in personalization and provides results during provider outages.
The Render service owns retrieval for Android and the web through the existing
`/v1/search` contract.

1. Reserve eligible first-page submissions before reading the cache. Coalesce
   overlapping searches and recent identical requests across instances.
   Suggestions, private phrases, refresh and continuation do not call providers.
2. Start the approved search engines before local recrawl work. The public
   configuration combines SearXNG Videos (Dailymotion and Sepia Search),
   the keyless Firecrawl and FreeSerp web indexes, and Internet Archive.
   The web indexes can nominate any eligible publisher. Keep credentials,
   account history and identifiers out of requests. Honor each budget and
   backoff independently. Firecrawl keyless access has per-IP daily limits.
3. Return available verified results promptly. Keep checking publishers
   through the leased queue. For two minutes a worker can remember up to
   48 canonical identities for each of 128 query fingerprints. Resolve these
   against current public publisher evidence independently of full-text
   matching. Recheck withdrawals, exclusion and relevance on every read.
   A restart drops this optimization. The durable index and queue survive.
4. Rank fresh matches alongside cached items. Intent and publisher diversity
   precede personal preferences. Signed continuations revisit displaced
   results using the existing duplicate filter. The web client can check
   for new results while a cached first page is visible.

Release baseline is `25626d778e8d7da561a19f089d2daf34431e7c6e` on the existing
free API. Before activation, update the search notice. To roll back, restore
the prior discovery grant `freeserp,searxng` and the baseline backend, preserving
later unrelated changes. No migration or Android build is needed. Measure
first and refreshed results separately, including empty searches. Domain
counts and candidate URLs alone cannot establish global coverage.

### Public creator and publisher discovery on December 28

For public video search, keep every relevant verified result eligible for
pagination across topics, languages and publishers. Use publisher diversity
to order work. Do not exclude a site on repeat searches. Keep private
phrases local, respect publisher permissions and remove withdrawn items.
The feed and the reviewed general-audience catalogue remain separate.

The public SearXNG request selects all languages and turns off optional
family filtering. It keeps the private and password exclusions. Carry both
engine pages through the adapter and verification queue, up to 30 links
per batch. Firecrawl also requests unrestricted public results without a
domain exclusion. On a full web page, check media-specific links early,
then fill unused places with other direct watch pages. A second partial
match from a publisher stays eligible behind the first round of leads.
New checks precede old retries at equal live priority. Host waits, API
budgets, privacy decisions and explicit denials still apply.

An embedded video can qualify independently of the article containing
it. Recognize unambiguous lazy iframe sources and discard share parameters
when deriving canonical watch links. Public first-hop discovery can finish
after the short UI poll while its original demand remains active. Check
the publisher's official metadata separately. Store the public oEmbed
author name with the bounded search context so a creator query can match
a video whose title omits their name. Keep the original title. Never use
an article title or snippet as publisher evidence. Existing videos acquire
the new context on their normal recheck.

Before this change a creator query returned three videos on two domains.
The old queue later reached ten on those same two domains. Seven warm
queries returned 30 distinct IDs across three domains, with only one query
reaching all three. Compare against this warm baseline as well as measuring
fresh submissions. The index is changing throughout. A short sample cannot
establish global coverage. The rollback point is `116d29c3` and its matching
public adapter source. No provider grant, billing or schema change is needed.

### Keeping discoveries until the publisher check on December 28

At `13f3997f` a live search found an embedded video after the initial poll.
The provider batch had reset the reservation to 30 seconds. Only nine seconds
remained for the linked video, which missed its publisher slot. For public
partial searches with outstanding checks, keep one 90-second publisher
interval from batch completion. Leave empty retries at 30 seconds. A late
worker cannot revive expired demand. Treat a ready, untried metadata child
as pending until claimed. Keep each publisher's actual wait intact.

If a page declares one official metadata target, its public title terms
can help a later submission find that pending URL again. Do not transfer
them to other links, use them as ranking evidence, store the query in a
job, or return an unverified result. Roll back this queue change alone by
restoring the dispatcher and frontier from `13f3997f`. No schema changes.

### Public catalogue coverage on December 28

Seven warm guest queries after `8f51bd31` returned 47 distinct videos on
four domains. Four searches included at least three domains. The creator
query from the original report reached 16 videos from three domains.
One local food search was still empty. This sample includes background
work and does not measure overall web coverage.

The PeerTube API check was applying the home feed's audience and reuse
criteria to public search. It also missed a real publisher whose legacy
thumbnail path was null. Public search now reads the instance's
[`thumbnails` metadata](https://docs.joinpeertube.org/api-rest-reference/api/operations/getvideos.html)
and verifies local identity, published state and public access. Keep the
original watch link and publisher creator context. Do not fetch images or
media. A listing grants no reuse rights or general-audience review. Existing
feed and editorial rules continue to apply separately.

Keep public discovery settings consistent in the Sepia fallback and optional
Google and Brave adapters. No grants or accounts change. Each catalogue
still gets at most two direct checks per lookup. Spend those checks on
unseen or stale candidates before repeating a recent verification. An
engine hint can nominate a creator match but only publisher metadata can
establish it. Restore the affected backend modules from `8f51bd31` to roll
back these changes. No database migration or client update is required.

### Numbered and compound video titles on December 29

The seven-query public sample on `de3dfbf7` returned 50 distinct videos on
first read and 61 after a 25-second refresh, across four domains. All 30
distinct IDs from the earlier warm sample remained in the refreshed pages.
Four queries reached at least three domains. One local food query still
had no matches. A separate Blender tutorial search grew from four to nine
results across four domains, including a Berlin university. These are
changing first pages, with background indexing between measurements.

Four submitted public titles containing numbers returned only local results
with discovery marked limited. Allow one short sequel number, a short model
label with media context, or a recognized video format. Also recognize
apostrophes and hyphens within words. Validate the whole phrase before
dispatch and preserve the number when matching. Keep unrelated numeric
identifiers, private markers, contact data and URLs local. This heuristic
does not identify every possible title or guarantee detection of private
information. Suggestions, refresh and continuation still stay local.
Existing providers, budgets, access checks and API contracts are unchanged.
Restore `video_discovery_providers.py` from `b5aa2351` to roll this change back.

### First-page creator coverage on December 29

On the observed creator search, a publisher-confirmed upload appeared
sixteenth behind clips mentioning the creator. With more title matches,
pagination could hide it entirely from the first page. Prefer an exact
publisher API label before cutting the candidate page and again when
ranking verified hits. Keep exact video titles ahead. Apply the existing
publisher rotation within the title-prefix tier and keep other videos
available through continuation.

The first line of oEmbed or local PeerTube API context can hold the public
display name. An exact match is a relevance signal. It does not authenticate
a creator. Never expose private ranking fields or apply the boost to engine
snippets, ordinary HTML descriptions or partial handles. Suggestions and
structured episode matching stay on their existing paths. Restore
`video_index.py` and `video_search.py` from `131d2c77` to revert this ordering.

### Live checks and tutorial relevance on December 28

[PR 254](https://github.com/inzyhere/Mobster/pull/254) went live on Render
at 02:11 IST as `feefe388`. The public site had the new provider notice.
Readiness passed. A guest search for “portrait lighting tutorial” had no
complete lexical match in the precheck. The site first showed a YouTube
video, then three links across two sites. “ABBA” showed 18 videos from
five hosts and reached 23 distinct URLs with pagination. Provider
reservations advanced for SearXNG, FreeSerp, Firecrawl and Archive.
Those counters cannot attribute an individual result to a provider.

“Kotlin coroutines tutorial” exposed a ranking error. Its four links
grew to five, but an unrelated tutorial outranked two matching course
chapters. For weak tutorial matches require all requested subjects in
publisher evidence. Include explicit lessons and multipart courses with
all subjects in the title in both live and cached results. Keep exact
tutorials first. The rollback target for this ranking change is
`feefe388` with the same provider settings.

### Multilingual discovery and publisher coverage on December 28

The pinned Dailymotion engine applied an English language filter even when
SearXNG requested all languages. The [standalone adapter](../search-engine/searxng_videos.py)
now removes that filter for global searches only. It requests one page of
20 and reserves room for up to ten Sepia leads inside the same 20-link
response. Family, public access and provider pacing settings stay in place.
The Internet Archive query builder now keeps combining marks in words such
as मराठी. Only tokenized terms enter its quoted title clauses.

Firecrawl now passes same-page alternatives to the existing queue check.
Both web inputs can replace up to three incomplete directory hints with
direct watch pages whose titles cover every topic, still within 12 places.
The gateway keeps weak partial titles out of extra results recalled by URL.
For example, street food from another city could stop the pending refresh
for “Nanded street food”. Those links can still lead to publisher checks.

In a paired test of the old and new adapters, eight real submissions
produced 40 and 81 distinct candidate URLs at relevance tier 20 or higher.
Both sets covered five domains and seven queries. Five queries gained links.
“Nanded street food” remained a miss. Repeated titles and unverified pages
make this a discovery measurement only. The test used French, Spanish,
Japanese, Urdu, Marathi and English phrases. Requests ran at different times.
Measure served results separately after publisher verification.

The production rollback point is `b13cf2d5`. Restore the prior search code
and matching public CLI source while retaining unrelated work. The provider
grant, database schema and client contract are unchanged.

### Live results and partial title checks on December 28

[PR 258](https://github.com/inzyhere/Mobster/pull/258) went live on Render
as `7526d864`. Eleven public searches with a ten-result limit returned
15 distinct video IDs across seven searches on the pre-deploy index.
The first responses after deployment had the same counts. A read-only
refresh about 25 seconds after each submission returned 22 IDs across eight
searches, with 21 distinct titles. The French crêpe recipe search gained
its first result. Marathi, Urdu, Japanese and Spanish searches gained more.
All seven additional IDs came from Dailymotion. The number of domains
stayed at four. The index continued updating throughout this small sample.
These counts measure returned links only. Relevance and playback need
separate evaluation.

“Nanded street food”, “नांदेड बातम्या” and “baile flamenco sevillanas”
still returned no matches. Nine street food leads from one site reached
the verification queue without mentioning Nanded in their titles. In
expanded public discovery, partial titles now share the existing limit
of one weak watch lead per publisher and six across a provider response.
Complete title, alias, spelling and publisher-context matches retain
priority. The separate landing-page budget and strict screening are
unchanged. Roll back this queue change to `7526d864` if needed.

Owner direction, 2026-12-16. Build a Google-inspired independent, global,
continuously refreshed video search engine, not a provider-catalogue
aggregator. Providers are optional discovery inputs, not coverage boundaries.

## Release policy

On December 26, 2026 the owner replaced the sequential release rule.
This section takes precedence over earlier instructions to wait for all
eight stages or to stop all releases while Stage 1 is open.

**Production.** Prioritize a stable beta. Commit and merge each verified
change promptly so work survives session limits. Select a reviewed revision,
compare it with the running version and protect concurrent work. Verify
the affected functionality, record a rollback target, deploy the approved
scope and check real requests. Monitor failures after traffic moves.
Block or roll back the affected change for a concrete security, privacy,
data-loss or critical functionality risk. Examples include exposing
private queries, returning withdrawn videos or breaking existing search.

**Continuous improvement.** Keep measuring independent discovery,
publisher breadth, cold and delayed results, indexing, freshness,
multilingual matching, relevance, personalization and latency. Publish
the limitations alongside the beta. Missing a coverage or speed target
alone does not block a working release. A quality test that misses its
target must still report the failure. A release does not close any
unverified milestone.

Use the [release checklist](../search-engine/AUTONOMOUS_SEARCH_RELEASE.md#beta-release-checklist).
Existing privacy, publisher rights, zero-cost and authorization rules
remain in effect. The API, web client and Android package can ship
independently when their shared contracts remain compatible.

## Engineering milestones

Respect actual technical dependencies. Work on independent milestones
in parallel and verify behavior before reporting completion.

1. **Independent open-web discovery** — discover diverse public video URL
   candidates from web snapshots, links, sitemaps and authorized indexes.
   Measure actual yield and domain diversity. No manual video indexing or
   hardcoded results.
2. **Scalable autonomous crawler** — reuse the existing Rust persistent
   frontier and robots-aware transport; durable scheduling, host fairness,
   checkpoints, failure isolation and bounded resource use. Reconcile with
   the existing PostgreSQL watch-validation frontier; no competing crawler.
3. **Continuous global indexing** — validate primary video evidence, dedupe,
   retain provenance, index verified metadata automatically. Keep Mobster's
   existing serving index authoritative. Coverage and safety admission are
   separate; never invent a safety decision or rights grant.
4. **Intelligent recrawling and freshness** — adapt revisit priority to
   changes, popularity, staleness and availability. Respect opt-outs and
   removals. Preserve last verified data where appropriate; don't serve
   withdrawn or expired evidence.
5. **Multilingual query intelligence** — recognize names, language,
   spelling, structured intents and exact episode/season constraints.
6. **Relevance and personalized ranking** — intent first, freshness,
   source quality, diversity and user signals second. Keep one canonical
   search API, ranker and pagination contract.
7. **Real-world coverage verification** — representative multilingual
   queries, changing topics, unrelated-domain discovery, measurable
   relevance and latency, durable indexing and recrawl/withdrawal tests.
   Full backend and cross-component regression checks. Never substitute
   provider hint counts or HTTP 200 for relevant serving results.
8. **Production deployment** — an ongoing activity across all milestones.
   Rehearse any required migration, merge reviewed changes, deploy and
   verify live results. APK only with explicit owner permission.

## Mandatory audit before every change

Read this roadmap, root AGENTS.md, docs/MOBSTER_VIDEO_SEARCH_REPLACEMENT.md,
search-engine/AUTONOMOUS_SEARCH_RELEASE.md, and any relevant feature docs.
Inspect canonical branch and active PR head, trace existing implementation
and callers (crawler, queues, index, ranking, API, UI, schema, tests),
review latest logs and evidence, and identify overlap. Fix actual defects
first. Document what was audited, the reason for each change, the exact
verification performed, and outstanding blockers. If docs conflict, follow
this owner direction for the goal while preserving existing security,
privacy, revocation, rights and budget constraints. Record reconciliations
explicitly; don't silently rewrite historical evidence.

## Constraints

Zero paid services; no manual indexing, hardcoded results or mandatory
fixed provider list. No duplicate crawler, index, backend, or ranker.
Respect robots, access controls, publisher permissions, privacy and
content safety. Do not bypass platform restrictions. Google's full index
is not freely available; independent broad coverage grows with the
available crawl budget. No claim of Google-scale completeness or real-time
freshness without measured evidence.

## Current checkpoint, December 27, 2026

The API runs [PR 244](https://github.com/inzyhere/Mobster/pull/244) at
`7be2e996`. See the [deployment checks](#freeserp-response-time-on-december-27).
It uses [FreeSerp Global](#public-web-search-on-december-27) alongside
Sepia Search and Internet Archive. Use available public search engines for
discovery while Mobster verifies, indexes and ranks the original videos.

With [PR 241](https://github.com/inzyhere/Mobster/pull/241) at
`9811fdc5`, a successful Home feed can resume the existing crawler
after a restart. See the [live check](#home-feed-recovery-on-december-27).

[PR 239](https://github.com/inzyhere/Mobster/pull/239) shipped the queue
fix at `b648258d`. Active searches now get priority at the
next eligible publisher turn. The [release check](#publisher-queue-release-on-december-27)
covers concurrency, the live topic probe and remaining limits.

### Initial web release

The [video search beta](https://search.mobster.online/) is live on its
own HTTPS host. [PR 237](https://github.com/inzyhere/Mobster/pull/237)
shipped the guest client at `8f06c418` using the existing production API.
See the [web verification and rollback steps](../web/search/README.md).
The earlier API release and the coverage measurements below remain separate.

At the initial web check, the public index held 107 records on five
domains. The earlier “Interview with Kim Cameron” control had a
`withdrawn` watch outcome and a `legacy` record. It was correctly absent
from the public view and the guest results. The reason for the publisher
check outcome was not recorded in that row. Keep withdrawals in effect.
Measure new admissions, withdrawals and successful rechecks separately
to explain changes in coverage.

## API checkpoint, December 26, 2026

**Production beta and discovery work are running in parallel.**
The search API now includes [PR 211](https://github.com/inzyhere/Mobster/pull/211).
See the [beta deployment record](#beta-deployment-on-december-26).
Stage 1 remains open. [PR 161](https://github.com/inzyhere/Mobster/pull/161)
landed in the [source consolidation](https://github.com/inzyhere/Mobster/pull/192)
at dc81ba0f. [PR 193](https://github.com/inzyhere/Mobster/pull/193)
added publisher, matching and scheduling repairs. The later API
deployment includes these changes. The two empty-index samples still
missed the deadline on seven of eleven submissions. See the
[paired results and deployment check](#combined-source-verification-on-december-26)
and the [field check](#publisher-slots-and-field-queries-on-december-26).

## Previous checkpoint, December 21, 2026

**Resume at stage 1.** The online repair, Android refresh and schema
changes remain in [PR 161](https://github.com/inzyhere/UniversalVideoExtractor/pull/161).
The canonical branch includes the earlier crawler, archive, queue and
verification fixes through #178. It now also includes archive player
recovery (#179), malformed anchor isolation (#180) and HTTPS deadline
checks (#181). Both hosted services still reported 78aeb62 after #180.

| Stage | Measured evidence and remaining work |
| --- | --- |
| 1. Discovery | Active. [Run 39](#publisher-scheduling-and-independent-discovery) reached 3/7 by 25 seconds. [Run 41](#four-independent-topics-on-december-21-2026) reached 1/4 on a different workload. All first responses were empty. The other three results in run 41 took 38–53 seconds and all four matches came from one publisher. |
| 2. Crawling | Four local repeats across four processes and twelve threads processed 24,576 controlled observations. No missed or duplicate observations or host overlap. Measure sustained throughput with independent live publishers. |
| 3. Indexing | Run 39 indexed 19 public records across three domains. Run 41 indexed six across two. All received embeddings. Verify coverage growth and source availability over time. |
| 4. Freshness | Local change, backoff, withdrawal, stale worker and restart checks passed. Longitudinal freshness remains unmeasured. |
| 5. Query understanding | Hindi guitar and name controls passed. The Urdu name control passed. The warm reader found both translated glacier questions in run 34. Run 36 found the Python lesson for Hindi, Urdu and a spelling variant. Check more languages and spelling variants on unseen data. |
| 6. Ranking | The [624-record replay](#retained-title-coverage-on-december-21-2026) found every expected identity in its first 20 exact-title results. All 41 broader queries still missed. Real intent and personalization quality remain open. |
| 7. Real-world verification | Guest and account WSGI checks, native regression tests and the run 35 Kotlin compile passed. Cold acquisition, judged relevance, long-tail coverage and end-to-end device behavior remain open. |
| 8. Production | All 95 rehearsal and 89 production checksums matched on December 21. A fresh recovery point, coordinated approval, readiness checks and a live verification are outstanding. |

Use the web-only workload separately from catalogue-assisted runs.
A hit after polling is a delayed hit. Warm replay, exact-title controls
and a successful topic switch measure different things. Recheck topic
fit on the actual publisher title and description. Leave production
unchanged while independent coverage and user-visible latency fail.

## Historical measurements

The historical combined run 17 returned five nonempty queries on four
domains and only three clear top matches. Run 28's single topic switch
succeeded after 7.046 seconds. The production projection experiment
returned 3/3 exact controls and 0/41 broader probes. The rehearsal
experiment on 624 public records and the live disposable runs use
different corpora.

Native metadata verification at 12b520c passed 144 Python and 234 Rust tests. Historical
retained-corpus acquisition at 242309e passed 110 Python tests, acknowledged
404 + 329 seeds across two cycles, and produced 256 eligible primary
identities (+42 compared with the previous 214), two new indexed domains.
Combined with historical snapshots: 1020 public records, 24 domains,
20/20 exact-title controls, 1/26 nonempty original probes (only historical
matches), 0/8 optional mixed-language probes. WAT unavailable, global CDX
zero candidates. Final round archived zero pages after widespread DNS
failures; final logged frontier 0 ready, 1198 pending. Mean original
workload latency 39.49ms, predominantly SQL. Semantic not configured
in the preceding metadata run. No production modification. See detailed
native evidence below for scope and limitations.

Hosted Buildkite cold-start build #5 at 05da8a7 compiled the native
Rust node and acquired 13 parser-eligible identities. Build #6 at
93a1a1e restored the exact private checkpoint and generated Cargo.lock
(checksums passed, both SQLite quick checks passed, 16 done / 4 queued,
WAT state and cooldown preserved). Resumed one bounded native cycle:
222 seeds acknowledged (200 video sitemap, 5 ordinary sitemap, 17
observed links); 100 processed, 99 archived, 97 general-indexed; 81
primary snapshot records and 81 distinct eligible identities versus 13
before (+68, all 13 retained, 3 new export domains with 56 identities).
Seven nominated origins, frontier 123 ready / 127 pending / 115 done /
0 failed. WAT not resampled due to persisted cooldown; global CDX zero.
New private checkpoint artifact uploaded. Build #7 at 71cb100 restored
only both saved exports (checksum verified) and ran the existing
snapshot-only verifier against disposable local PostgreSQL 16, C.UTF-8,
UTF8. All 81 rows became unique public projection records across 5
domains, all with descriptions. Migrations ready; planner statistics
refreshed. Exact-title controls 5/5, original 0/26 and optional 0/8
queries nonempty; all 34 returned zero retrieved candidates. Mean
2.18ms across 34, 2.06ms across original 26, 1.94ms mean SQL; small
corpus and empty results are not a comparable latency improvement over
the retained native workload. Verifier exit 3 (structural gate false);
hosted job completed successfully because the measurement executed.
No relevance or release pass. No production connection or network
acquisition. These hosted-corpus records are separate from the retained
Termux baseline of 1020 public records / 24 domains / 1 of 26 original
probes. Public-view eligibility does not certify general-audience
safety or playback authorization.

Owner correction (2026-12-17): prioritize actual demand-triggered
search. Independent background acquisition is complementary, not a
manual indexing task or a substitute for query-driven coverage.
An insufficient first-page search automatically dispatches relevant
discovery, validates original publishers, stores crawl/index evidence,
and returns newly indexed ranked videos progressively. Publisher and
topic diversity must grow autonomously with real demand. Use existing
Google public video-result adapter when authorized, zero-cost access is
available; no Google HTML scraping, bypass, paid activation, or fixed
publisher boundary. Existing providers remain optional discovery hints,
not source-of-truth replacement.

Build #8 at 3a63da6: native demand/admission regressions 50/50 passed
in 1.616s; real SearchGateway + Discovery + maintenance against initially
empty disposable PostgreSQL returned results for all five live queries
(5/5, each initially zero, first response zero). First verified result
elapsed 5.033/9.037/11.046/5.024/5.021s; mean 7.03s. Ten actual free
provider calls (Archive and Sepia). At last query response nine public
records, one automatically nominated background origin and four durable
watch jobs; final count after worker cleanup not measured. No seeded
results or manually registered publishers, no runtime Google credentials
or live Google calls, no independent objective relevance judgments.
This establishes actual cold-start demand path on a small workload,
not universal coverage or a release pass. Prior historical corpus metrics
remain separate. Continue verifying diverse long-tail queries and actual
open-web demand acquisition, improve response time and publisher/topic
breadth with existing durable frontier and only permitted free sources.
Retain build #6 autonomous background checkpoint; do not use snapshot-only
growth as the main demand-search milestone. Standard Free plan 2000
monthly Linux AMD64 vCPU minutes; actual subscription and remaining
allowance not directly verified. Recheck raw usage before more jobs.

### Independent demand-frontier expansion (implementation checkpoint)

Owner reiteration: do not restrict discovery to a static list of video
providers. Search requests must drive independently discovered publisher
and topic coverage; no manual URL seeds or text-document search results.
This change adds migration 095 to the existing watch frontier (not the
serving index): independently discovered public WAT page/anchor/URL-slug
terms are retained only as unverified scheduling hints, with a GIN lookup.
Insufficient searches promote matching due jobs ahead of unrelated work,
including when no catalogue is configured. The existing live observer
must establish primary video evidence before canonical index projection.
Verified watch pages can nominate bounded new cross-origin video links
into the same frontier, preserving denied origins and robots policy.
Generic authorized web discovery routing now uses an adapter capability
rather than a hardcoded Google/Brave/Tavily name list; Google remains an
optional authorized input. Backend WAT acquisition uses up to eight
samples, reusing existing bounds and backoff. Anonymous Firecrawl web search is also an optional URL-hint input via the
same web capability, not a publisher list. Its official keyless REST
allowance is free and per-IP capped; no credentials, billing activation,
scrape options, or quota circumvention. See https://docs.firecrawl.dev/rate-limits
and https://www.firecrawl.dev/search. Availability and result quality must be
measured in live gateway requests with the catalogue lanes disabled.
No new service, manual
publisher registry, ranking engine or duplicate index. Build #9 at e5272d4: 66/66 native demand, provider admission and WAT tests
passed. Two live gateway queries with video catalogues disabled got 9
and 8 web hints (5/6 relevant according to the shared ranker), 2 and 0
eligible direct publisher candidates, zero verified visible results in
25.103s and 7.039s. Eight actual WAT files, no failures, zero strong
evidence hints, 16 shape hints; six origins nominated and 12 jobs queued.
At the second response seven origins, 14 typed frontier jobs, zero public
domains. Build process passed; release gate failed. Thus do not declare
Stage 1 complete. The measured bottleneck is between search hints and
original-publisher observation. Generic web candidates with opaque public
paths may enter the bounded existing validator without being called
structured evidence; explicit content/access/robots checks and independent
primary-video evidence remain binding. The web-only search request skips
the hosts already excluded from direct HTML crawl by the pre-existing
YouTube policy, not from the overall engine; no included publisher list.
Build #10 at c768283: 66/66 native tests passed. Same failed Hindi Python
query produced 8 hints / 7 relevant, 7 distinct eligible publisher
domains (versus 0 previously), and 7 added jobs; actual WAT 8/8 samples
again, 16 hints, 6 origins, 12 jobs. At 25.108s there were 13 origins,
19 typed jobs (14 pending, 3 retry, 2 withdrawn outcome), zero indexed
and zero public results. Build passed execution but serving gate failed.
Publisher discovery breadth improved; video-result coverage did not.
The next repair puts public web hints directly into the existing
transactional frontier, removing duplicate direct HTML verification and
delayed batch enqueue. Three bounded workers claim different origins via
the existing per-origin leases/cooldowns, not three new crawlers. Strict
screened and provider API evidence lanes remain unchanged. Build #11 at a7eed82: 67/67 focused native tests passed (including
concurrent distinct-origin leases and deferred web validation). Repeated
the same actual general-web-only Hindi Python query without catalogue
providers or seeded index: 8 hints, 7 relevant across 7 publisher domains,
7 eligible queued. WAT 8/8, 16 hints, six additional origins, 12 jobs.
At 26.667s 13 origins and 19 durable typed jobs: 4 pending, 6 retry,
9 withdrawn outcomes, 15 processed versus 5 processed in #10; no
verified visible records. The upstream search call took 419ms vs 5745ms
in #10, not an attributable latency improvement or serving success.
The native lease parallelism is verified and the observed pending queue
drained faster; release gate is still false. Next fix actual primary-video
acquisition: discover relevant video links from public nonvideo candidate
pages through the existing observer/frontier, without promoting articles,
course navigation or embeds as results, and preserve publisher access
policy. Do not repeat catalogue-only or snapshot-only tests as a primary
milestone. No production mutation, merge or paid activation.

Historical checkpoint (retained): Stage 1 is in progress, not complete. The existing repository already has
Rust crawl/recrawl, SQLite frontier, WARC/Tantivy, snapshot export/import,
Common Crawl CDX/Parquet sampling and ingestion tooling. The new WAT source
must complement those components, not replace them or create another
durable crawler. Existing PostgreSQL watch validation remains the serving
admission path. The observed Termux run at db6d0c8 returned 2/5 queries and
four visible records; broad coverage failed. Rehearsal schema 090,
production 060. WAT live feasibility, automated eligibility, source policy,
full regression and release remain unverified. No production deployment
or paid service authorized by this document.


Reference: https://developers.google.com/search/docs/fundamentals/how-search-works

## Owner correction — public metadata search (2026-12-16)

Do not require manually registered publishers or a positive general-audience
review merely to return independently verified public video metadata links.
Public discovery and general-audience certification are separate policies.
Keep explicit publisher opt-outs, known restricted/blocked decisions,
withdrawals, freshness, video-only evidence, URL checks, legal/access
restrictions and privacy. Unknown is not certified safe. Do not invent
publisher grants, rights, ratings or playback guarantees. Existing strict
general-audience view remains available for that distinct purpose. Replace
manual-only origin acquisition with automated policy-aware eligibility,
not automatic editorial trust. Migration 091 and all serving lanes implement
the public metadata policy in the active PR; source acquisition policy and
full release verification remain outstanding. This correction supersedes
conflicting earlier mandatory positive-review serving requirements.

## Reconciled execution checkpoint — 2026-12-16

The binding development order remains 1–8 above. The active PR #161 at
57b656c is 194 commits ahead of the canonical feature/mobster-discovery-feed
branch, zero behind. Prior iterations implemented dependent ranking and
query features before acquisition was proven. These implementations are
retained but do not advance the verified milestone.

| Stage | Evidence and disposition |
| --- | --- |
| 1 | INCOMPLETE. Live eight-file WAT sample at 59f1645 produced 17 hints across six hosts, including a false positive subsequently corrected. Latest autonomous nomination/routing not yet verified against live acquisition. |
| 2 | PARTIAL. Existing Rust frontier and automatic local lifecycle implemented. Prior native Rust suite 232 passed; previous single-origin live crawl processed 300 HTML pages but exported zero primary videos. Host-file-free latest lifecycle unverified. |
| 3 | PARTIAL. Previous real snapshot 749 raw rows after two imports; rehearsal public view now 624 records/20 domains, schema 092. Fresh independent acquisition-to-serving not demonstrated. |
| 4 | PARTIAL. Recrawl/retry/withdrawal changes have isolated evidence, not current end-to-end verification. |
| 5 | PARTIAL. Multilingual aliases and bounded typo recall implemented; full integration pending. |
| 6 | PARTIAL. Intent-first and personalized diversity changes implemented; contextual relevance unproven. |
| 7 | FAILED. edb702c live demand run: 3/5 nonempty, only 1/5 plausibly satisfactory on title review, four indexed, mean 20.49 s. Rehearsal representative corpus query coverage 0/10. |
| 8 | PENDING. Rehearsal schema 092, production 060. No promotion. |

**Resume at stage 1, not another ranking or scheduler refinement.**
Use the existing WAT sampler and Rust lifecycle in a fresh local-only
work directory, without a manual publisher file, catalogue providers,
or production DSN. Sample eight WAT files with the existing function;
measure actual candidate/domain yield, automatic registry expansion,
seed acknowledgement, processed frontier jobs, and primary-video export
count. Reuse the existing native executable: compare 59f1645 to 57b656c
shows no Rust node changes. Zero verified export is a failed acquisition
checkpoint, not a reason to manufacture metadata. A successful bounded
run establishes a path, not worldwide completeness. Then prove durable
resume, projection and recrawl, and only then repeat contextual search
evaluation and release tests. Fix only measured defects blocking the
earliest unfinished milestone. Keep historical release records intact.

Independent execution blocker rechecked in this environment:
DNS resolution for data.commoncrawl.org, index.commoncrawl.org,
archive.org and github.com fails with EAI_AGAIN; local native PostgreSQL,
Cargo, psycopg, pgserver and wordfreq are unavailable. Existing Termux
native runtime has worked. Use one consolidated runtime check when
needed, no dependency reinstall or Rust rebuild merely to repeat tests.
Rehearsal readback: 624 eligible records, 20 domains, one registry row,
two watch jobs. No production mutation in this audit.

### Stage 1 measured follow-up

At efcd433 the automatic, host-file-free WAT lifecycle nominated three
origins and acknowledged six seeds, processed six jobs (five archived,
one deferred), and exported zero primary videos. Stage 1 remains
INCOMPLETE; Stage 2's automatic nomination/queue-admission subcheck
passed, but live primary-video acquisition did not. At e1cbce8 the
sampler now distinguishes archived video evidence from weak URL hints;
nine isolated assertions passed, native/live tests pending. Next use
the existing Common Crawl Parquet/WARC bootstrap alongside WAT, with
the same local-only lifecycle and no catalogue or manual publisher list.
Measure actual live export and eligibility. No dependent feature work,
production promotion or claim of global completeness.

### Stage 1 acquisition follow-up — 1d0fe68 (2026-12-16)

The owner ran the combined Parquet/WARC + WAT local-only lifecycle.
Archive manifest: 119 references/119 hosts, 3,128,267 compressed bytes.
Two archive records imported; range fetch at line 4 returned HTTP 503,
checkpoint retained, archive status deferred with retry_at 1797402930.
Zero archive primary-video candidates. Eight WAT samples, one failed,
zero evidence-led hints, eleven shape hints; seven eligible seed URLs
after filtering, three origins, seven acknowledgements, five archived
HTML pages, two pending, zero primary-video exports/eligible rows.
No DB applied. Stage 1 is still incomplete.

Both WAT runs occurred in the same UTC six-hour sampling window; the
sampler deterministically chooses its manifest offset by that window.
Assuming unchanged manifest contents, restarting a fresh workspace
during that window selects the same file paths. Repeating that probe
is not an independent coverage experiment. Do not increase the sample
budget or loosen admission merely to get nonzero counts.

The existing archive checkpoint is at
mobster-global-n0h9_ya1/work/archive-bootstrap/a4e405a74bf6d19b86309ce2.
Reuse its immutable manifest and native node after its recorded
cooldown; do not recreate a fresh archive workspace. If the retry
again returns 503, retain checkpoint and report upstream unavailability;
no alternate endpoint or repeated immediate retry. Continue to distinguish
archive candidates from live-verified video records. No ranking changes,
new crawler, paid API, or production promotion justified by this log.

### Stage 1 strategy correction — repeated archive 503 (2026-12-16)

Owner resumed the immutable archive checkpoint at 559e985. Import
resumed after line 3, imported/indexed three further HTML records, then
HTTP 503 at line 7. Five total imported across both attempts; zero
primary-video candidates. Checkpoint recovery worked. Do not retry
archive range reads again as the next milestone check. Retain the
archive checkpoint and its cooldown.

Separate the URL-index input from archived-response retrieval. Reuse
the existing open_web_video_seeds.py Parquet URL extraction (local
DuckDB), then video_lifecycle.lifecycle with automatic scope, candidate
file input, WAT=False, federated=False, no archive_parquet and no DSN.
This directly validates automatically extracted public publisher URLs
under existing crawler network/robots policies, without a Common Crawl
range request, fixed host list or new implementation. Use a bounded
1000-candidate extraction, up to 8 per registered domain, and existing
150-page/300-second live cycle budget. Keep the existing data/work
directories; no re-download or rebuild. Existing registry policy needs
multiple candidate observations or linking-publisher evidence for
ordinary URL hints; do not label URL references as verified metadata.
If no new publishers are selected or exports remain zero, record
failure rather than relaxing the policy or repeating blindly.
This is a different acquisition experiment, not proof of global
coverage or permission to publish. The current container DNS check
for Common Crawl data/index hosts and GitHub returned gaierror -3.
Live execution requires the owner's existing runtime. No source-code
change or production mutation.

### Stage 1 automatic direct acquisition — d1a070a

Owner log: 1000 candidate URLs across 563 registered domains, 12 new
origins (15 total), zero sitemap candidates, 83 acknowledged seeds
including 59 observed-link candidates, 83 processed, 79 HTML archived,
77 general HTML indexed, 85 seconds; 86 done/4 pending cumulative
frontier, zero primary video exports and zero projection eligible.
Batch search correctly did not run. No production write. Counting
archive log host prefixes gives 58 of 79 pages from one previously
nominated origin, mostly collection and sort routes. This confirms
weak-link amplification, not a PostgreSQL or ranking failure.

Audited AGENTS, roadmap, replacement/release docs, active PR (203 ahead,
zero behind before changes), inventory, lifecycle, seed merger, URL
filters and automatic verification harness. Commit 9d69666 prioritizes
independent seeds before observed-link hints, bounds weak candidates
to eight per host group per cycle (four observed links per exact host),
rejects explicit collection browse/sort patterns in weak hints and
applies existing public/document checks. Evidence-led metadata lane
unchanged. Budgets defer candidates, not permanent domain limits.
Regression fixtures 5fcbe2c added. Seven isolated assertions executed
on reconstructed changed functions with previous local URL helpers;
passed. Partial wrapped-log URL replay reconstructed only 33 of 79
URLs; not a full replay or measured crawl improvement. Native suite
and live acquisition unverified. Stage 1 remains incomplete; no
ranking changes or production promotion. Next inspect archived HTML
evidence offline before another live run; do not blindly repeat the
same candidate crawl. Existing checkpoints preserved.

### Stage 1 offline diagnosis and evidence-led bootstrap

Owner offline WARC inspection at 1e53dce: 85 archive records, 82 parsed
HTTP 200 pages, 3 non-success responses, 11 publishers, largest 62
pages, one structured VideoObject, zero explicit video OG types, zero
OG video fields, two native video tags, 13 iframe pages, 68 self-canonical
matches, ten denied by Python parser, zero opt-outs, zero parser errors,
zero accepted Python observations. Archive data not modified. This is
aggregate Python evidence, not an exact Rust rejection trace; the one
structured object is not known to be a valid primary public video.
Do not relax admission on this evidence.

Read-only Neon rehearsal inventory: 624 public records across 20
domains, including five earlier primary records at two origins from
the failed direct crawl. The earlier individual video URLs differ
from the recent browse/landing routes. This supports using historical
video evidence for discovery, not treating the old records as current
or assuming every page on those origins is a video.

Commits fd4c3f4 and 0e95798 add optional prior-snapshot bootstrap to
the existing automatic lifecycle/verification harness, reusing
directory_batches and the existing metadata-candidate lane, four
historical fetched URLs per exact host, total up to 128, retaining
existing non-YouTube HTML policy. No manual publisher list, extra
archive download or source API. Live validation remains necessary;
old records are not directly imported to manufacture a positive gate.
Fixture b210375 added, not run here. Compare current live exports
separately from historical hints, and distinguish revalidated URLs
from newly discovered ones. This is a warm-start experiment, not proof
of independent new-publisher discovery. Stage 1 remains incomplete.
Production unchanged. Use the owner's already exported continuous
snapshot 1797287321148910086 and existing automatic Termux command with
--bootstrap-snapshot; no Rust rebuild or dependency installation.


### Stage 1 warm-start result and offline retrieval isolation — 2026-12-16

Owner Termux verification at 561fb4e: 23 historical hints, automatic
scope 27 hosts, 14 sitemap hosts, zero sitemap/WAT/public-topic
candidates, 76 combined seed acknowledgements, 55 processed, 52 archived
and general-indexed pages, 25 primary-video snapshot records. Disposable
PostgreSQL projection: 25 eligible/raw/public records across eight
domains. All ten representative queries returned zero results (mean
20.73 ms); release and structural gates failed. No production mutation.
WAT was disabled for this run, so zero WAT candidates is not a new
live WAT failure. Snapshot export is not proof of 25 newly acquired
identities or new-publisher discovery; provenance and overlap remain
unverified. Six pending frontier entries remained. Adult-oriented URL
pages reached the general crawl archive; their serving eligibility was
not established by the log. Timestamp variants of a YouTube watch URL
also reached the archive; investigate normalization independently of
serving deduplication.

Audited active draft PR #161 (561fb4e, 210 ahead/zero behind canonical),
AGENTS, roadmap, replacement and release docs, lifecycle and historical
hint tuple contract, snapshot bridge, serving search_index and ranker.
Commit c204670 adds a snapshot-only verification path and exact-title
positive controls using one real projected record per domain, bounded
to 20 controls. It records retrieval and post-rank identity matches,
and the pre-rank returned count for each representative query.
No changes to serving policy, ranking or crawler admission. A failed
positive control requires investigation of the retrieval/normalization
or ranking stage, not a blanket relaxation; a passing control plus
zero representative matches calls for corpus coverage investigation.
Positive controls do not satisfy broad topical coverage. Replay the
existing snapshot 1797407898132227421 in disposable local PostgreSQL;
no new crawl or native rebuild. Native PostgreSQL/Cargo unavailable in
this environment and git ls-remote failed DNS resolution; connector
source edit succeeded, runtime verification pending. Stage 1 remains
incomplete. No production change, merge, APK or paid service.


### Stage 1 dependent retrieval defect — offline positive controls

Owner snapshot replay at 324dec0: 25 public rows / eight domains.
Four of eight actual indexed-title controls retrieved and ranked their
expected identity. The other four returned no candidate at all. All ten
representative queries also returned zero, mean 5.49 ms. No network
acquisition or production mutation. Retrieval failure is now isolated
from ranking for the failed controls; broad corpus coverage remains
unproven independently.

Audited AGENTS, roadmap, prior replacement/release audit, current
verification harness, snapshot bridge, video_index, video_search,
query expansion, native PostgreSQL bootstrap and index unit tests.
Read-only Neon rehearsal confirmed title_tokens is generated by
to_tsvector('simple', title) and database datctype is C.UTF-8.
Using the four failing log titles in a SELECT VALUES expression, the
existing Python-split term form failed three of four native FTS
matches: HTML numeric entities are skipped by the document parser,
while slash-separated dates are stored as single lexemes. The
original raw title passed all four native FTS predicates. Cyrillic
matched in Neon; the local native bootstrap uses --no-locale, so its
locale is a separate unverified cause. No database writes.

0cb7216 adds a bounded raw-query plainto_tsquery alternative to the
ordinary and expanded lexical retrieval paths, retaining the existing
index, eligibility/freshness constraints, strict episode/CJK/suggestion
paths and Python ranker. 159dcab adds mock SQL regression assertions;
not executed here. 23f8dab and 4a93a196 make local locale explicit and
report actual locale and failed-control lexemes. No schema or admission
changes. Native local PostgreSQL absent and direct Git DNS failed.
Replay the same immutable snapshot with --postgres-locale C.UTF-8
if supported by Termux, and run the focused index unit tests. Native
end-to-end pass, full regression and corpus growth remain pending;
do not proceed to ranking refinement or merge on a partial result.


### Focused index test follow-up — 2026-12-16

Owner Termux at 65abfbd: 12 index unit tests executed, 10 passed,
two failed. The new native-parser recall mock test passed. The
exact-title priority test expected the ordinary lexical parameter
tuple, although both words select the existing one-edit expansion
branch. The multilingual test expected a whole-query alias, although
the current implementation uses separately bound concept groups.
These failures do not establish a native SQL failure. The shell's
&& prevented snapshot replay and locale testing from running.

17f7ace corrects both assertions to check the actual bound concept
groups, native raw-query alternative, spelling predicate, original
query, ranking-order checks and pagination parameter count. No
serving-code change, no weakened eligibility or ranking gates. Re-run
the focused suite and snapshot-only verification independently so
both outputs are available even if one fails. Direct Git DNS still
fails in the assistant environment; local PostgreSQL unavailable.
Updated assertions have not been executed here. Stage 1 incomplete;
production unchanged.


### Retrieval gate passed; resume independent acquisition — 2026-12-16

Owner Termux at 8b798dc: 12/12 index unit tests passed (exit 0);
disposable PostgreSQL C.UTF-8 collation and ctype, UTF8 encoding;
25 eligible/raw/public records across eight domains. All eight sampled
exact-title identities retrieved and ranked, versus four previously.
All ten representative queries still returned zero, mean 5.08 ms.
Snapshot exit 3, structural and release gates failed. No acquisition
or production mutation. This verifies the sampled retrieval correction,
not full multilingual relevance or representative coverage.

Reaudited AGENTS, roadmap, replacement/release docs, active draft PR
#161 at 8b798dc, lifecycle scope and publisher registry, Parquet seeds,
inventory, seed merger, ingestion and verification harness. Inventory
previously counted a URL separately when present in both the observed
frontier and candidate input. Equal-evidence hosts were sorted
alphabetically; the warm-start log showed adjacent Kristin-prefixed
names among new hosts. f9bf16b deduplicates exact URL evidence across
inputs and uses a stable host digest to break ties, retaining evidence
priority and admission rules. This removes an ordering bias, not a
guarantee of relevant publishers. ea773cf adds regression fixtures.
2f70c76 adds bounded snapshot comparison with explicit baseline union,
new identities, new domains and strictly newer observation timestamps;
eef3cf2 adds comparison regression fixture. Baselines are currently
parser-eligible records only, not an exhaustive historical inventory.

Next: use the existing 1000-URL candidate file, persistent registry,
frontier and native executable for one bounded 150-job/300-second
cycle, without historical bootstrap seeding; compare the resulting
cumulative export against both the 25-video snapshot and the older
continuous-index snapshot. No new WAT/WARC/Parquet download, manual
host list or provider API. Distinguish identities absent from these
baselines from truly first-ever discovery; inspect live acquisition
evidence. Existing lifecycle may still process known pending jobs.
The new tests have not been executed here: direct git ls-remote
again failed DNS; postgres and initdb not installed. Stage 1 remains
incomplete; no ranking/serving changes, production writes, merge or APK.


### Independent publisher expansion verified; low-yield frontier follow-up

Owner Termux at a73a9e1: 40/40 focused tests passed. Without historical
bootstrap hints, registry grew from 27 to 39 hosts; 18 sitemap hosts,
zero sitemap candidates, 89 seed acknowledgements, 61 processed,
55 archived, 66 general-index operations, 47 seconds. Cumulative
export 27 records, nine public domains, nine of nine sampled title
controls retrieved and ranked. Comparison against 758 distinct
parser-eligible historical identities found two absent identities,
both on kritikoi.com, 25 overlaps and one strictly newer observation.
This demonstrates bounded new-domain acquisition and local serving,
not a first-ever global discovery or scale guarantee. All ten
representative queries remained empty, mean 6.30 ms. Production
unchanged. Eight pending jobs remain.

Reaudited AGENTS and binding roadmap, previous replacement/release
audit, current inventory/seed merger, lifecycle and ingestion,
verification harness and existing lightweight CDX sampler. The log
shows recurring YouTube time variants and collection/trending routes.
Direct candidate files were also spending the weak per-host allowance
on seeds already owned by the persistent frontier. 2df4c48 filters
active and recently completed depth-zero direct hints before budget
selection, leaving due recrawls to the existing frontier, preserving
source-specific acknowledgement lanes; extends weak collection
rejection. 78d8603 adds regression coverage. 51c55f3 normalizes
numeric time offsets on weak observed www.youtube.com watch links
through the existing canonical helper, deduplicates them and skips
aliases whose canonical depth-zero job is already active/completed.
No change to source access, explicit metadata lane or serving policy.
33e24dc adds regression fixtures. Existing already queued timestamp
jobs are not deleted. No Rust rebuild, schema or ranker change.

Next run one bounded continuation on the existing candidate pool,
with all three prior snapshots as comparison-only baselines, and
check new direct-hint suppression counts alongside actual live
identity/domain gain. No repeated archive range requests, no manual
publisher list or forced query results. If yield remains low, the
next acquisition experiment must broaden independent inputs rather
than repeatedly refine this fixed sample. New unit tests and live
yield not yet verified. Local git ls-remote failed DNS resolution;
postgres unavailable. Stage 1 remains incomplete, no merge, deploy,
APK or paid service.


### Broaden independent input after fixed-sample coverage plateau — 2026-12-16

Owner Termux at f975c6a: 43/43 focused tests passed, 51 registered
origins (up from 39), 21 sitemap hosts, zero sitemap candidates,
82 combined seeds/acknowledgements, 54 redundant direct hints
suppressed, 58 observed link candidates, 84 processed, 75 archived,
119 general-index operations in 62 seconds. Cumulative export 37
raw records, 32 eligible/visible records on nine domains, versus
27 previously. Relative to 760 parser-eligible baseline identities,
four identities absent, 28 overlapping, one newer observation, zero
new domains. Nine of nine sampled title controls retrieved and ranked.
All ten representative queries empty, mean 5.49 ms. Production
unchanged. Eleven pending jobs. The approximate 4/75 new-identity
yield is not a per-page classification rate. This establishes limited
coverage growth but not a useful global search corpus.

Reaudited AGENTS, roadmap, replacement/release docs, active draft
PR #161, existing downloader/rotation, lifecycle and extraction
contracts. The prior verification uses a fixed local Parquet
partition and cached candidate file. A hash tie-break cannot diversify
the underlying domain distribution. Stop repeating this sample.
92f9ccf makes single-partition rotation prefer sampled manifest
positions farther from excluded partitions, subject to existing
HEAD size checks and hard byte cap; ffa6c4d covers the selection.
Manifest position is a heuristic, not proof of geographic, language
or topic diversity. 1e68390 exposes the existing dataset rotation in
the independent verification harness as an explicit mutually exclusive
source; uses the prior download plan as exclusions, no old candidate
file or historical seeds unless explicitly requested. 0aa4f29 adds
a mocked lifecycle contract test. New code/tests not run here.

Next use a separate disposable local crawler root to isolate the
new partition's acquisition from old pending frontier jobs. One
partition, up to 768 MiB explicitly requested by the operator,
existing resumable transfer, 5000 candidate extraction limit,
150-job/300-second soft live crawl budget, existing PostgreSQL
projection and comparison against the latest and older snapshots.
No provider-specific seeds, WAT/WARC sampling, production writes,
merge, paid service or APK. New download can fail on storage, network
or size bounds; never bypass those bounds. Reuse checkpoints if
interrupted. Existing crawler data preserved. The representative
query evaluation is on this run's snapshot alone, not the union of
all historic corpora. Stage 1 incomplete.


### Distinct partition acquired; drain existing candidate pool — 2026-12-16

Owner Termux at ffb4d41: 54/54 focused tests passed. Distinct
CC-MAIN-2026-47 partition downloaded (584.3 MiB), interrupted
at 465.5 MiB and successfully resumed. Extracted 3221 URL hints
across 566 registered domains. In isolated mobster-global-broad-v1
root, 12 provisional origins added, 94 sitemap candidates from
one host, 183 combined seeds acknowledged, 40 processed, 28 archived,
24 general-index operations, 42 seconds. Frontier ready 0, pending
155, done 28, failed 0; the trace reports origin/network cooldowns.
Snapshot 1797411017217336223 contains three public eligible records
from www.packingmach.com, all absent from 764 parser-eligible
comparison identities. One of one sampled title controls passed;
all ten representative queries empty, mean 7.83 ms. No production
change. The candidate pool is not exhausted; no additional partition
download is warranted on this evidence. 566 refers to registered
domains in extracted hints, not validated publishers.

Reaudited AGENTS, roadmap, replacement/release notes, draft PR #161
at ffb4d41, scope expansion, cycle/ingestion, lifecycle, dataset
rotation and verifier/test contracts. Keep origin cooldowns, robots,
existing 12-origin per-cycle nomination budget, 150-job/300-second
soft crawl budget and all admission rules. 62ac6b3 exposes cached
automatically extracted seed files and one-to-six existing lifecycle
cycles with 300-second spacing in the local-only verification harness.
1001613 retains the last actual export from the same invocation
when a later cycle is idle, without changing publication decisions
or reading stale results from prior invocations. 40ea096 and
6ed2c73 add regression fixtures. New tests have not been executed:
direct Git DNS resolution failed; postgres/initdb/duckdb not installed
in the assistant runtime.

Next: three bounded cycles against the same broad-v1 data/work root
and its existing dataset partition-000/seeds.txt, not the old K/L
partition, with no dataset redownload, no historical bootstrap,
no new crawler build or additional service. Compare against the
current broad-v1 snapshot, latest old-root snapshot and historical
continuous-index snapshot; evaluate the cumulative broad-v1 export
in disposable C.UTF-8 PostgreSQL. Report per-cycle frontier states
and actual eligible identity/domain gain. Multi-cycle continuation
is a bounded acquisition experiment, not a completed autonomous
production scheduler. Stage 1 and representative search coverage
remain incomplete. No production writes, merge, APK or paid service.


### Bounded exploration of single-candidate publishers — 2026-12-16

No new Termux multi-cycle output supplied; do not infer a successful
run. Latest observed result remains 54/54 tests and three indexed
videos from the broad-v1 partition. Audited AGENTS, active draft
PR #161 at 3bbc7bb, roadmap, replacement/release notes, publisher
inventory and lifecycle registry, candidate extraction, sitemap
checkpoint/acknowledgement and affected tests.

The provisional registry required at least two distinct weak URL
observations or a linking publisher, except for stronger archive
hints. An origin with one otherwise eligible video-shaped URL could
therefore never be explored; the 200-entry inventory could also hide
all such origins. 600f0da exposes a bounded extra singleton sample to
the existing nomination path, without expanding the normal review
inventory. 956955d reserves up to three of the existing 12 new-origin
slots per cycle for singleton exploration when stronger evidence is
available; remaining slots can be filled from either lane if the
other is exhausted. Strong archive hints retain precedence, exact
origin/alias checks and sitemap/robots/network policies remain
unchanged. This changes provisional crawl selection only, never
index admission. 425d7e7 adds fixtures for more than 200 multi-URL
origins and for a singleton-only pool across cycles. No new crawler,
provider list, download, database or ranker. The new tests are not
executed here; checked container DNS for github.com, which failed;
postgres and duckdb executables absent.

Use the already requested three-cycle broad-v1 cached candidate
verification after pulling this update, if it has not started.
If the earlier invocation is already running or complete, preserve
its log and do not launch overlapping crawls. Measure actual eligible
video/domain gain before further acquisition changes. Stage 1 remains
incomplete; production unchanged, PR remains draft, no APK or paid
service.


### Projection rejection accounting — 2026-12-16

No new multi-cycle runtime log supplied. Last measured 54/54 tests,
three eligible broad-v1 records and zero of ten representative queries.
Reaudited AGENTS, roadmap, release/replacement notes, draft PR #161
at 7ec3e34, crawl-round export validation, ingestion, snapshot parser,
actual URL/row/specific-metadata helpers, verification and projection
tests. The older fixed sample exported 37 records but only 32 were
parser eligible; the reasons for those five losses were not reported.
This does not establish that rejected records ought to be admitted.

9bdb9a8 adds optional aggregate first-rejection counters directly
to the existing projection parser and directory iterator, also printed
by its local CLI. Categories distinguish malformed records, invalid
public URL, document/navigation, cross-origin, invalid thumbnail,
observation time, freshness window, invalid video row, nonspecific
metadata, invalid identity, and per-shard duplicates. No URLs or
titles are added to diagnostics. Admission predicates, freshness,
newest duplicate selection and database upsert remain unchanged.
7d70b0a tests reconciliation and equality with diagnostics disabled.
64a2c67 reports projection counts, raw manifest records, distinct
database rows and public view rows in the existing verifier.
Counters are per-shard and do not establish global distinctness;
the report also gives actual database row count. Rust-side HTML
classification failures before export are not measured by these
counters; do not equate them with crawler-wide rejection reasons.

New tests not executed here: actual container check returned no
github.com DNS result and no postgres/initdb or DuckDB/psycopg
Python modules. Use the same pending cached three-cycle experiment,
not a new download or competing crawler. A read-only replay of a
known export via mobster.crawled_video_snapshot can obtain counts
without PostgreSQL or network. Stage 1 remains incomplete; no
production mutation, merge, APK or paid service.


### Latest focused regression verification — 2026-12-16

Owner Termux fast-forwarded ffb4d41 to cb91b29 and ran
test_common_crawl_index_sample, test_video_dataset_rotation,
test_video_discovery_cycle, test_video_lifecycle,
test_verify_independent_search, backend.tests.test_video_index
and backend.tests.test_crawled_video_snapshot. All 65 tests
passed in 2.670 seconds. This verifies the new singleton nomination,
cached continuation, same-invocation export retention and projection
diagnostics fixtures, alongside the existing regression suite.
No live acquisition was invoked in this command. The simulated
publication and network errors in unit test fixtures are expected
and do not establish real network or database access. The last
measured broad-v1 live corpus remains three eligible records from
one domain; ten representative queries still empty. No new
production evidence.

Next run the previously documented three-cycle cached continuation
on broad-v1 with its existing 3221 seed URLs and persistent frontier.
Do not redownload a partition or repeat the now-passed test suite
unless code changes. If acquisition is already underway, retain
that run's results instead of launching a competing worker.
Stage 1 remains incomplete; no deployment, merge, APK or paid
service. No crawler or serving code change in this checkpoint.


### Three-cycle live continuation and media evidence bug — 2026-12-16

Owner log after 311bab1: three cycles completed with 150/145/150
processed jobs, 146/134/129 archives and 144/129/120 general
index operations. Scope 24/36/48 origins; cumulative exports
22/28/48; pending 127/117/136; final 76 ready, 439 done, zero
failed. Zero sitemap candidates across these cycles. Final snapshot
1797413877938308932: 48/48 parser eligible and public rows on five
domains, 45 identities absent from 767 comparison identities and
three previously unseen domains; five of five exact-title controls
passed. All ten representative queries empty, mean 6.07 ms.
An explicitly adult-oriented result was retrievable in disposable
public search. Podcast domains also contributed results; the log
alone cannot distinguish audio-only versus video episodes.
Production unchanged. No new product content restrictions inferred.

Reaudited AGENTS, roadmap, release/replacement notes, draft PR #161
at 311bab1, Rust metadata classifier, primary admission, export,
rebuild-index and existing tests. Found a concrete classifier flaw:
any absolute HTTP(S) src on an HTML source tag was accepted as
video evidence, including audio and picture sources. 470f06b
requires explicit video MIME or a recognizable video path for
otherwise untyped source tags, rejects explicit audio/image MIME
and common audio extensions, and retains native video src evidence.
Regression fixtures cover audio, pictures, ambiguous source tags
and legitimate video. JSON-LD, iframe and OG evidence unchanged;
this is not proof that all podcast results are false positives or
that all media URLs play. Extensionless untyped source-only video
may now require other evidence. No publisher-specific exclusion or
policy change. Rust compiler/cargo absent here and Git DNS lookup
returned no result; new Rust tests not executed.

Existing primary markers are not retroactively reclassified by
the code change alone. Build the updated node in the existing
Termux build cache and replay the already downloaded WARC using
the existing rebuild-index path, preferably in an isolated local
data directory. Export and compare the reclassified corpus without
network acquisition; do not replace the original live frontier or
production index. Stage 1 incomplete, no merge/APK/paid service.


### Owner clarification: universal video search, not editorial curation — 2026-12-16

Owner explicitly rejected category-based product restrictions.
A result from a particular content category, genre or podcast publisher
is not by itself a search-engine defect or release blocker. Continue
universal public video discovery, relevance and coverage, with existing
explicit legal/access/safety policy, opt-outs and real video evidence.
No new category filters or provider restrictions.

Reaudited latest draft PR #161 at fd71596, AGENTS, roadmap,
release/replacement notes, native media classifier and its fixtures,
and cached dataset extraction. The prior 470f06b change was too
narrow for genuine native video elements with extensionless nested
sources. 5ed6fa5 follows native video/audio/picture context in the
existing classifier; recognizes extensionless sources inside video,
including HLS MIME hints; ignores commented or script-literal tags
in the tag scan and does not treat audio/picture sources alone as
video evidence. Existing JSON-LD, Open Graph, iframe and explicit
source evidence lanes remain. Added regression assertions; compiler
and cargo absent, github.com DNS resolution returned no address
in this runtime. No new test execution claimed.

Existing 48-record export remains the last measured live corpus.
Next offline WARC replay in an isolated local index using the
updated Rust node, then resume broad acquisition as previously
documented. No new dataset download for replay, no change to
production index or original frontier, no merge or APK. Existing
category-related policy and heuristics not changed by this patch.


### Verified native replay; accumulate coverage rather than isolate each sample — 2026-12-16

Owner Termux at f7f688b: all 233 Rust node tests passed, zero
failures (7.45 seconds test execution); debug binary built.
Isolated archive replay root mobster-replay.sy7fgu reported 416
document indexing operations and 48 video exports. All 48
parser-eligible and public, five domains, all 48 identities overlap
the prior broad-v1 snapshot, no new identities or observations.
Five of five title controls passed; all ten representative queries
empty, mean 9.75 ms. No network acquisition or production mutation.
Build warnings and local timezone fallback did not prevent replay.
No new classifier change justified by this run.

Reaudited AGENTS, roadmap, release/replacement notes, draft PR #161,
lifecycle, cached source extraction, existing projection upsert and
verification tests. Earlier coverage comparisons counted identities
across samples but retrieval evaluated only the current sample.
d6f19b3 enables repeatable cached candidate files and explicit
additional snapshot inputs for cumulative disposable evaluation.
No historical snapshot becomes a crawl seed via --include-snapshot.
The existing importer preserves observed timestamps and canonical
upserts, no new serving index or ranker. Reports primary and
additional input counts separately; coverage_delta remains primary
snapshot only, batch_summary identifies combined evaluation scope.
5c329ab and b29a709 add input validation and regressions. New Python
tests not yet executed. No new Rust code, no native rebuild required.

Next evaluate existing broad-v1 and previously acquired exports
together in disposable PostgreSQL, without downloading anything or
treating old observations as newly discovered. Continue live
acquisition from the cached candidate pool afterward; no category
curation, production change, merge, APK or paid service. Stage 1
remains incomplete pending useful real-world search coverage.


### Cumulative retrieval attribution — 2026-12-16

No new cumulative-run log received. Reviewed the latest PR at
f4911f0, existing parser canonical identity, upsert and retrieval
contracts. A combined nonempty query alone cannot show whether
the primary crawl corpus contributed any matching video.
67b28b4 reports ranked identity membership in the primary snapshot
versus included snapshots only, per query and in an aggregate
summary. The primary membership set is collected in the existing
projection pass only for combined evaluation; no new database table,
ranker, source fetch, admission policy or serving changes. A shared
identity counts toward primary membership regardless of which
snapshot contributed the newest metadata; this is not a measure
of newly discovered identities or metadata provenance.
a397609 adds canonical-URL attribution fixtures.
New tests not run in this environment; no native PostgreSQL or
GitHub DNS resolution available. Existing running acquisition
does not need to stop or restart; use its original output, and
apply this reporting change in the next evaluation. Last observed
48-record corpus and 0/10 representative queries remain unchanged.
No production mutation, merge, APK, new download or category filter.


### Cached autonomous continuation — 2026-12-16

Reviewed AGENTS, roadmap, release/replacement notes, current draft PR
at 39033d8, lifecycle, CLI and lifecycle tests. The existing lifecycle
CLI forced WAT on whenever no manual host file was supplied, even when
the operator already had cached candidates. 4153a98 fixes the CLI
default: cached or other configured discovery inputs do not implicitly
trigger WAT; host-free cold start without inputs retains WAT by default.
Explicit --wat/--no-wat is supported. Automatic scope growth, robots,
origin scheduling, persistent frontier, existing publication boundaries
and video admission remain unchanged. No extra worker or scheduler.
64d5f56 covers six CLI configurations without live acquisition.
Tests pending: current container has no cargo or PostgreSQL and no
GitHub DNS resolution. Last observed native replay and coverage remain
48 records, five domains, 0/10 representative queries. No new user log
received; if cumulative verification is running, do not start another
worker against its data. No production changes, merge, APK, category
filter or paid infrastructure.


### Cumulative live verification and network slowdown — 2026-12-16

Owner Termux fast-forwarded f7f688b to 3bf030b; all 24 focused
lifecycle/verifier tests passed in 1.868 seconds. Same cached 3221
candidate URLs, no dataset download. Three live cycles: scope
60/72/84, processed 150/150/84, archived 142/126/2, exports
61/81/81. Final frontier ready 117, pending 488, done 721,
failed 0. Third cycle log includes 80 explicit deferrals and
two archived responses (one 200 and one 404); elapsed 220 seconds.
Final snapshot 1797416891026286727 has 81 primary records,
33 identities absent from 812 historical baseline identities,
three new domains. Combined evaluation 878 input records,
869 parser eligible, nine nonspecific metadata, 845 distinct
public records across 16 domains. All 16 exact-title controls
passed. One of ten representative queries returned results
(Blender, ten results, all included-snapshot-only). Zero primary
query matches, 14.97 ms average, release false. No production writes.

Audited AGENTS, roadmap, release/replacement notes, PR #161
at 3bf030b, crawler retry/robots paths, frontier cooldown logic
and Python frontier status/ingestion tests. Third-cycle log does
not distinguish robots, HTTP fetch, DNS/TLS or publisher status
failures; the existing frontier persists last_error. Before
altering scheduler/cooldown behavior, obtain read-only aggregate
error categories from the local SQLite frontier and inventory
cached candidate files for broader acquisition. No new Rust or
Python serving changes justified by this log alone. Preserve
robots, Retry-After, existing frontier and all local exports.
Stage 1 incomplete; no merge, APK, production changes or paid
services.

### Frontier diagnostics and realistic query evaluation — 2026-12-16

Owner read-only frontier report: 370 no recorded error, 65 HTTP fetch failures, 39 robots endpoint failures, 12 DNS resolution failures, 2 HTTP 520, total 488. Underlying HTTP failure details unavailable; no evidence to weaken politeness or retry handling. Owner confirmed two cached primary inputs: broad-v1 partition-000/seeds.txt (242966 bytes) and global-n0h9_ya1/work/direct-publisher-seeds.txt (71444 bytes). Use both in existing lifecycle, no new dataset download. Other generated combined/sitemap files are not independent inputs.

Owner rejected generic-only testing. b3af1a2 separates ten smoke queries from sixteen synthetic natural-language intent probes, supports a bounded independent UTF-8 --query-file, and reports per-workload coverage and latency without claiming judged relevance. cdae088 adds regression fixtures. These are evaluation-only; no query-driven corpus seeding, hardcoded serving results, category filter or ranking change. Synthetic examples are not real traffic; independently collected consented or labeled workloads remain necessary for true relevance evaluation. New tests pending; native runtime unavailable here. Resume existing broad-v1 frontier using both cached inputs and previous cumulative exports. No production changes, APK, merge or paid service.


### Real-world workload result and ready-frontier draining — 2026-12-16

Owner Termux at 219b561: seven verifier tests passed in 0.041 s.
Two cached inputs 4221 distinct candidate URLs, scope 96, 35
sitemap candidates, 184 combined acknowledged seeds. One crawl
round processed 150 jobs, archived 137, 139 general document
indexing operations, elapsed 154 seconds. Final frontier
ready 456, pending 531, done 858, failed 0. Snapshot
1797418729436796990: 103 raw, 102 parser eligible identities,
21 absent from the immediately previous 81-identity baseline,
three new domains, two reobservations. Combined 900 raw input
records, 890 eligible within shards, 866 distinct public
records, 19 domains. Exact title controls 19/19; smoke 1/10
(Blender only, included historical snapshot), synthetic intent
0/16, mean 10.06 ms overall; release false, no production changes.
The verifier exercises lexical search plus rank, not the optional
multilingual E5 semantic recall or full demand-serving route.
Absence of candidates cannot alone distinguish content absence
from retrieval weakness. Existing semantic module requires
local model and runtime; do not claim semantic failure from this run.

Reaudited AGENTS, roadmap, release/replacement notes, PR #161
at 219b561, lifecycle, ingestion, crawl round, lexical/semantic
retrieval and tests. 844c0c6 and 76af890 expose the existing
ingestion rounds through the lifecycle and verifier so ready
work can drain without repeating sitemap discovery or waiting
five minutes between every 150-job batch. Existing ingestion
stops when no ready jobs remain, keeps persistent frontier,
disk checks, per-origin cooldowns and per-round immutable
exports. Default remains one round; next verification uses two
rounds and one discovery cycle, no sleep between rounds.
5aac690 and ce39bdd add/extend regression assertions.
No new scheduler, crawler, provider restrictions, Rust rebuild
or dataset download. Tests pending. Stage 1 remains incomplete,
no production mutation, merge, APK or paid infrastructure.


### Multi-round verification and incremental dataset rotation — 2026-12-16

Owner Termux run: 32 focused tests passed in 2.182 seconds.
Two cached input files yielded 4221 candidate URLs; automatic
scope 108, 32 sitemap hosts, one sitemap candidate, 189 seeds
acknowledged. Two consecutive ingestion rounds exported 118 and
135 raw records respectively. Final snapshot
1797420723314391801: 134 parser-eligible identities, 32 absent
from the prior 102-identity baseline, no new indexed domains.
Final frontier ready 418, pending 453, done 1125, failed 0.
Combined 932 raw input records, 922 eligible within shards,
898 distinct public records across 19 domains. Exact-title
controls 19/19, smoke 1/10, synthetic intent 0/16, overall
mean lexical retrieval/ranking 10.07 ms, release false. No
production changes. The multi-round continuation works; more
records from the same cached inputs did not improve query
coverage or indexed domain diversity.

Reaudited AGENTS, roadmap, release/replacement notes, draft
PR #161 at 83e6d54, cached Parquet extraction, dataset rotation,
existing downloader and verifier tests. The verifier previously
made rotation mutually exclusive with cached candidates and
always passed target total partitions=1, which prevents further
rotation in a root that has completed its first partition.
094ea97 permits cached candidate files alongside explicit
rotation, repeatable exclusion plans from the same collection
and an explicit total partition target. It reuses the existing
rotation checkpoint, crawler data and frontier, preserves
completed samples, and acquires at most one partition per cycle.
8321309 adds regression coverage; latest changes not yet
executed in Termux.

Next optional live run: same broad-v1 root, existing two
cached sources, one cycle with target two completed partitions
and a 768 MiB maximum new partition download. This is a
material network/storage cost even though no paid service is
used; do not claim it is a no-download run. Previously consumed
partition plans supplied by the operator are exclusions; all
completed entries in this root are also excluded. Earlier
separate samples are not automatically identified by their
seed text files. Manifest spread is a heuristic, not proof
of domain diversity. Preserve old frontier and exports, no
query-specific seeding, category filters or new crawler.
Stage 1 remains incomplete; no production change, APK or merge.


### Second dataset partition and observed-link discovery fairness — 2026-12-16

Owner log Transfer Dock_Text_20261216175445.txt at 366dd17:
9/9 focused tests passed in 0.120 s. New Common Crawl partition
554.8 MiB, 4561 candidate URLs across 688 registered domains;
rotation reached two completed partitions. Automatic scope
120, no sitemap candidates from 32 attempted hosts. Two rounds
exported 155 and 181 raw video records. Final snapshot
1797423695368097517 contains 180 parser-eligible identities,
46 absent from prior 134-identity snapshot, two new indexed
domains. Combined input 978, eligible within shards 968,
944 distinct public records across 21 domains. Exact-title
controls 20/20; smoke 1/10, synthetic intent 0/16, overall
8.77 ms, zero-result rate 96.15%, release false. Frontier
ready 301, pending 371, done 1408, failed 0. No production writes.

The owner explicitly objected to repeated manual Termux testing.
Consolidate independent verification and avoid requesting a
device run after each small change. Reaudited AGENTS, roadmap,
release/replacement notes, PR #161, discovery cycle, lifecycle,
ingestion, snapshot parser and regression tests. a5b8da0 gives
observed links priority inside the existing weak seed budget
and shares their four-slot cap across base/www aliases, leaving
capacity for direct inputs. Weak path hints representing explicit
pagination, cookie settings or email-like malformed relative links
are rejected; metadata-backed routes retain their existing lane.
Examples of wasted requests occur in the actual owner log.
This is structural URL triage, not an editorial topic restriction.
6df0d0e adds two regression tests. Eight isolated local Python
predicate/quota assertions passed; these are not the full repo
suite. Container git access failed DNS for github.com, cargo and
postgres unavailable. Full regression/live verification deferred
to a consolidated milestone, not another owner command now.
Stage 1 incomplete; no new dataset download, production change,
merge, APK or paid service.


### Existing explicit-seed quota ownership — 2026-12-16

Audited current draft #161 at 8f70912, AGENTS, roadmap,
release/replacement docs, discovery and test helpers, native
Frontier::enqueue, requeue_stale_done, seed-file acknowledgement
and crawl-run recrawl paths. Explicit depth-zero re-enqueue
does not change an existing job, including old done and failed
states. The previous weak direct-hint filter let those no-op
entries consume discovery slots. ed47082 suppresses all exact
existing depth-zero jobs from direct weak selection; stale
recrawl remains owned by the existing native scheduler. Depth-
positive promotion and new seeds remain available, and source
acknowledgement inputs retain their original path. Known
observed timestamp aliases also skip canonical explicit seeds
in every state. No frontier rows changed, no retry bypass,
no new category filter. 593706a updates regression fixtures.

Executed four isolated Python/SQLite tests here using the
changed helper and exact alias lookup SQL: all states plus
promotion, read-only DB byte comparison, 1205 input URLs across
multiple query batches, duplicate/order preservation, empty
or missing frontier, and alias lookup across all four states.
All four passed (0.026s). This is not a full checkout or
native integration test; git DNS failed, cargo/postgres absent.
Do not request another owner Termux run for this patch. Retain
prior live 944-public-record / 21-domain checkpoint, release
false; no production changes, merge, APK or new download.


### Exact-origin discovery within shared publisher budgets — 2026-12-16

Audited AGENTS, roadmap, release/replacement notes, draft PR #161
at f5d0ad6, discovery cycle, lifecycle registry, sitemap discovery
and affected tests. Found a structural coverage gap: weak
candidate inventory and nomination excluded every host in an
already registered base/www group, although merge_seeds requires
the exact origin. Genuine observed or cached watch links on the
other origin could therefore remain permanently unselected.

d437a16 retains candidate-backed exact alternate origins in
inventory, while novel groups retain priority and bounded
exploration. 368eee8 gives existing-group alternate origins a
two-slot reservation within the existing twelve-origin cycle
budget and allows remaining capacity when novel groups run out.
No speculative host synthesis, no permission or robots transfer,
no change to group-level seed and politeness budgets. Strong
archive hint priority is preserved. 6e8f00d and ebfc43d add
regression cases for saturated new-group inventory, no invented
aliases, observed-link evidence and exact seed admission.

Executed six isolated Python selection fixtures reconstructed
from the changed logic with simplified URL predicates; all
passed in 0.011 seconds. This is not execution of the repository
test suite or a native crawl. Container has no cargo/postgres
and github.com hostname resolution failed. Consolidate full
verification; no additional owner Termux command now. Last
live checkpoint remains 944 public records, 21 domains, 1/26
nonempty queries. Stage 1 incomplete. No production changes,
merge, APK, dataset download or new content restriction.


### Automatic reuse of completed local dataset inputs — 2026-12-16

Audited AGENTS, development order, release/replacement docs,
canonical branch lifecycle and draft #161 at 94d2d03, dataset
rotation, lifecycle, verifier and affected tests. Found that
completed URL-index inputs stopped participating in subsequent
runs unless the operator explicitly repeated the seed-file
paths or opted into dataset rotation again. This is contrary
to durable autonomous discovery and wastes operator effort.

29a34b1 adds read-only completed-cache discovery using the
existing rotation.json checkpoints. 889e4f0 rejects symlink
dataset roots. Incomplete/uncommitted partitions are not read,
invalid or missing committed checkpoint inputs are reported
rather than silently discarded. 78789b4 and 91a331d combine
completed cached inputs with explicitly supplied/rotated files
in the existing lifecycle and deduplicate paths and URLs.
Host-free CLI continuation defaults to no new WAT acquisition
when a completed cache exists; explicit WAT and dataset
rotation choices still work. 676e1b0 permits the verifier
to resume a root with completed dataset inputs without
repeating discovery source flags. No additional state store
or crawler. External standalone seed files are still explicit
inputs; this change does not infer paths in other workspaces.

5e7e418, e2787f7 and 274402d add repository regression cases.
Seven isolated local unittest fixtures executed in 0.019s
using the copied changed cache helper and input union logic:
missing cache, uncommitted files, multiple collections and
read-only contents, invalid paths/missing entries, symlink
seed/root, and duplicate explicit/cache inputs. All passed.
Full repo and native integration tests not run here; git
hostname resolution failed, cargo/postgres absent. Live
coverage not remeasured. Last verified checkpoint remains
944 public records across 21 domains, 1/26 query coverage.
No new owner command, data download, production mutation,
APK, merge, category restriction or paid service.


### Optional dataset transfer failure isolation — 2026-12-16

Audited AGENTS, roadmap, release/replacement docs, active draft
#161 at b7c39b3, existing cache resume, lifecycle, Common Crawl
downloader and affected tests. A temporary failure in explicitly
requested optional dataset rotation could terminate otherwise
available cached discovery and frontier processing. 3e6bf47
introduces DownloadDeferred (RuntimeError subclass) for exhausted
transfer retries and long server backoff. 001e131 distinguishes
temporary connection/HTTP failures from local integrity,
permanent HTTP, storage and configuration failures. After a
temporary failure, committed cache inputs and existing frontier
can continue; no further rotation attempt in that invocation.
Dataset deferral is logged and retained in cycle status.
Partial files, conditional range/ETag validation, retry policy
and disk checks are unchanged. Restart still requires observing
the server's backoff; no persistent cross-invocation cooldown
added. a174787 and 1f1d413 add regression cases.

Locally executed six isolated fixtures (copied transfer loop,
cache helper and simplified lifecycle flow), 6/6 passed in
0.023s, including backoff, exhausted retries, unchanged partial
bytes, fatal ETag, cache continuation and error classification.
Also reran prior cache (7/7) and alias (6/6) isolated fixtures.
These 19 checks are not the repository/native integration suite.
Current container git hostname resolution remains unavailable;
cargo and postgres absent. No live remeasurement, download,
production change, merge or APK. Last measured search remains
944 records, 21 domains, 1/26 nonempty queries; Stage 1 incomplete.
No further owner Termux command at this checkpoint.


### Durable dataset retry deadline — 2026-12-16

Audited AGENTS, roadmap, release/replacement notes, draft #161
at f82259d, lifecycle, rotation and Common Crawl downloader.
e55320e preserves Retry-After duration in typed transfer
deferrals, including HTTP-date values. 73112dc persists a
workspace-local next-due checkpoint atomically under the
existing lifecycle lock. Optional dataset acquisition is
deferred across lifecycle invocations until the deadline;
cached discovery and frontier processing remain independent.
The default deferral is at least one hour, never shortening
a longer recorded server delay. No new scheduler or network
source. 2cbff61 and 6a95dc3 add date parsing, partial retention
and restart regression cases.

Actually executed seven isolated Python unittest checks in
the local container, using copied retry parser, deadline
helpers and existing atomic_write code: seconds, HTTP dates,
malformed/missing headers, persistence, no deadline shortening,
invalid checkpoint and HTTP-derived deadline. 7/7 passed in
0.025 seconds. The new full lifecycle restart regression
was added but not executed here. cargo/postgres absent and
github.com hostname lookup returned no address.
The cooldown applies to dataset acquisition within the same
lifecycle workspace, not standalone downloader invocations,
other workspaces or independent discovery adapters. No live
query measurements, downloads, production writes, merge or
APK. Stage 1 remains incomplete; no owner Termux run requested.


### README and video-shaped candidate coverage — 2026-12-16

Owner requested README update before further development.
ccf5d17 documents the independent video search architecture,
latest actual rehearsal measurements (944 public records,
21 domains, 20/20 title controls, 1/10 smoke, 0/16 synthetic
intent, 8.77 ms local mean), limitations and draft release
status. Existing product vision and license retained.

Audited AGENTS, roadmap, release/replacement notes, canonical
extractor, draft #161 at 353cb41, shared Parquet/CDX candidate
predicates, discovery cycle and native/backend primary-video
admission. The shared weak-hint extractor excluded every
podcast path even when the route had explicit episode/video
shape, and omitted on-demand routes supported by native
primary-video validation. 3e73a56 and corrective 536681c
(final source checked exactly against the intended small diff)
retain those candidate shapes. 074b878 was an intermediate
correction to a malformed replacement; the final extractor
restores the original body. Bare podcast and on-demand
collections do not become watch-shaped solely by this change.
Existing document exclusions, access/safety rules and actual
primary-video admission remain unchanged. No audio-only result
admission is authorized. 6d10bb5 updates regression fixtures.

Five isolated Python unittest checks executed in the container
against copied final regex literals and export helper; all five
passed (0.005 s). GitHub direct DNS lookup failed; DuckDB, Rust
and native PostgreSQL are unavailable, so the actual Parquet
SQL and full repository tests remain pending. Previously
committed seed files are not retroactively re-extracted by this
patch. Live corpus size and yield are not remeasured.
Stage 1 remains incomplete; no production write, merge, APK,
new download or owner Termux command.


### Expand existing local samples before new downloads — 2026-12-16

Audited AGENTS, binding roadmap, release/replacement docs,
draft #161 at 4c9c0a9, rotation checkpoints, shared Parquet
extractor, lifecycle caller, input bounds and tests. Existing
completed partitions retain only the first bounded candidate
sample; updating discovery predicates alone does not revisit
those files. 7160612 adds an optional exclusion list to the
existing balanced extractor before per-domain ranking.
4630cd7 adds an atomic supplemental seed file per committed
local partition, at most one extraction per lifecycle cycle,
up to 5000 additional candidate URLs per partition. Original
seeds, Parquet and rotation checkpoints remain untouched.
Local plan identity, size and Parquet magic are checked.
Missing local Parquet/CLI or insufficient disk does not
trigger a download. 148d3bf integrates this into the existing
lifecycle. No new crawler or publication route; candidates
still require normal validation. 4980e07 and 500c040 add
SQL and rotation regression cases.

Executed 6 isolated Python unittest fixtures in the local
container (0.023s), with the copied supplement function,
fixture cache/export dependencies and injected extractor:
novel-only output and no repeat, empty result checkpoint,
missing Parquet, invalid magic, extraction failure and disk
reserve. All passed. Actual DuckDB SQL, full repository
suite and native crawler verification were NOT run (DuckDB,
cargo, PostgreSQL unavailable). No real dataset was scanned
or downloaded here. Last measured corpus remains 944 records,
21 domains, 1/26 nonempty queries. Stage 1 remains incomplete.
No production modification, merge, APK or owner Termux command.


### Isolate unavailable retained archives during supplemental discovery — 2026-12-16

Audited AGENTS, binding roadmap, release/replacement docs,
draft #161 at d013d41, cached rotation and supplement
helpers, extractor SQL/CLI, existing lifecycle, downstream
watch-route selection, ingestion input rules and regression
fixtures. Optional retained Parquet files with incorrect
size/header/footer previously raised a fatal ValueError
before later committed partitions could be considered.
170f207 skips missing or structurally damaged optional
Parquet, reports collection/partition and reason, and
continues looking for a usable retained partition. It
preserves original seed files and rotation checkpoints and
does not download replacements or extract from invalid
archives. Invalid plan identity, unsafe paths and malformed
checkpoints remain fatal. At most one SQL extraction attempt
per cycle remains unchanged; a DuckDB failure is reported and
the existing crawl can continue, but repeated SQL failure on
the first eligible partition can still delay subsequent
supplements. 5690c43 adds the regression case.

Executed four local unittest fixtures against a manually
copied supplement/cache helper and Parquet checks, with
injected extractor and simplified seed export/read helpers.
All four passed (0.022s): missing/corrupt followed by healthy
partition, incorrect size rejection, plan identity mismatch,
and SQL failure preserving original seeds. Actual DuckDB,
full repository and Rust/PostgreSQL integration were not run.
Container check confirmed no DuckDB Python module or CLI,
cargo, postgres or psycopg; github.com DNS failed. No live
data was acquired. Last measured checkpoint remains 944
public records, 21 domains and 1/26 nonempty queries.

Do not equate further helper patches with search quality
progress. Prioritize consolidated execution of the changed
discovery and serving paths on an available native runtime
and measure actual new video identities and independent
query coverage before declaring Stage 1 complete. No
production changes, merge, APK, new download or owner
Termux command in this iteration.


### Consolidated exact-source Python checkpoint — 2026-12-16

Audited AGENTS, binding roadmap, replacement/release notes and
active draft #161 at 9446698 (canonical base 82857c2). Reopened
the actual latest retained-archive rehearsal log: its final
batch summary still reports 1/26 nonempty queries, 96.15% zero
results, 8.77 ms mean, structural/release false.

Instead of adding another runtime patch, staged the complete
current extractor and rotation modules and their complete
repository test files in a disposable local directory. All
four local git hash-object values matched the fetched GitHub
blob IDs exactly:

- video_dataset_rotation.py: cbe956b3a758827802191b673c6e32409ac6f670
- test_video_dataset_rotation.py: 08c16b5e3b1784b5e463b6b74767b302e1df628d
- open_web_video_seeds.py: d3215b6610aa05fdc135fa9bb7dd4c209cce5785
- test_open_web_video_seeds.py: 414a15dd1b56259a211ef8f97abe42583e3ac86e

Copied the actual read_lines, atomic_write and verify_parquet
dependency functions; the network acquire dependency was a
deliberately unavailable stub (rotation tests inject downloads).
Executed python -m unittest test_video_dataset_rotation
test_open_web_video_seeds -v: 11 cases, 9 passed, 2 skipped
(DuckDB unavailable), zero failures/errors, 0.070s. This is
a targeted run of exact source/test files with staged dependency
helpers, not a full checkout or native integration run. Real
Parquet extraction, lifecycle orchestration, Rust crawl and
PostgreSQL serving remain untested at current head.

Confirmed direct GitHub DNS fails and DuckDB CLI/Python, cargo,
postgres/initdb and psycopg are absent. No code changes, live
acquisition, APK, production write or merge. Do not count
synthetic test fixture candidates as new indexed videos. The
next substantive gate is consolidated native execution with
retained local data, not additional small speculative patches.


### Consolidated native rehearsal outcome — 2026-12-16

Owner-provided Transfer Dock_Text_20261216185926.txt was read
in full (2,000 wrapped lines). The supplied fragment starts
during sitemap discovery, omitting the checkout/test summary
and supplemental extraction diagnostics; neither the exact
tested revision nor a full unit-suite pass can be certified
from this fragment. Active draft #161 head at review is
090e138.

The lifecycle reports 132 approved origins, 32 sitemap hosts
with zero candidates, 580 acknowledged combined seeds, 9541
fresh direct hints, 929 suppressed direct hints, 149 reviewed
link candidates. Two native rounds processed 150 jobs each,
archived 124 and 104, indexed 118 and 94 general documents,
elapsed 193 and 233 seconds. Exports grew to 203 then 215
raw records. Final snapshot 1797427211947542034 has 214
parser-eligible identities, 34 absent from prior 180-identity
baseline, one new indexed domain, zero reobservations.
Final frontier ready 436, pending 719, done 1640, failed 0.
Combined snapshots: 1012 raw input, 1002 eligible within
shards, 978 unique public records across 22 domains, up
from 944 across 21. Exact-title controls 20/20; smoke 1/10,
synthetic intent 0/16, zero-result rate 96.15%, mean local
lexical retrieval/ranking 10.63 ms. All returned probe
results came from included historical data; none from
primary corpus. Structural pass false, topical relevance
unverified, release false, production modified false.
Dataset rotation disabled; this log does not establish
whether supplemental extraction ran or yielded new URLs.

Stage 1 remains incomplete. Candidate count and exact-title
retrieval are not evidence of broad intent coverage. The
next substantive audit must distinguish corpus coverage
from title-only retrieval failure, improve independently
discovered domain/metadata diversity and evaluate the
existing semantic and serving paths without benchmark
seeding or new arbitrary topic restrictions. No further
owner command requested for this log review; no runtime
change, merge, deployment or APK.


### Complete native verification log reconciliation — 2026-12-16

The owner supplied the original mobster-consolidated-verification.log,
rather than the truncated Transfer Dock excerpt. It confirms a
fast-forward from 366dd17 to 090e138 and the consolidated six-module
unittest execution: 78 cases in 3.637 seconds, 76 passed, two skipped
(optional Python DuckDB module absent), no failures or errors.

Actual native DuckDB CLI supplemental extraction completed on
CC-MAIN-2026-47 partition-000: 3221 previous candidates, 1688
additional candidates, no skipped partitions. Three committed local
seed files plus the explicit cached input produced 10470 distinct
combined candidate URLs. No new dataset download. The earlier
rehearsal entry's missing checkout, unit-suite and supplement evidence
is therefore resolved. The original log confirms the same 214 primary
eligible identities, 978 combined searchable records, 22 domains,
20/20 exact-title controls, 1/26 nonempty probe queries, 0/16 complex
probes, and false structural/release gates. This confirms the
supplementation and existing native crawl/projection path, not broad
search relevance or end-to-end serving. Stage 1 remains incomplete.
No further owner command, runtime code change, merge or production
modification is requested for this reconciliation.


### Ordinary publisher sitemap discovery — 2026-12-16

Audited AGENTS, binding roadmap, release/replacement notes,
active draft #161 at d6d4bbf (canonical base 82857c2),
native consolidated log, existing sitemap importer,
policy-aware harvester, publisher checkpoint/acknowledgement,
and weak seed merge contracts. The actual last run attempted
32 sitemap hosts and obtained zero candidates. This does
not prove why each host yielded zero. Source inspection
identified that ordinary sitemap URL sets could never supply
crawl hypotheses, even for watch-shaped paths, and a successful
robots response without advertised maps ended discovery.

a042cc4 adds opt-in conventional /sitemap.xml probing after
successful robots retrieval when no maps are advertised,
prioritizes video-named child maps within the existing map
budget, and collects up to 64 same-origin, robots-allowed
watch-shaped URLs lacking video declarations. The existing
strict metadata importer does not ingest these weak hints.
fbef3df excludes explicit video declarations from this weak
lane across maps in the same harvest. This is not an
override of explicit restrictions or access policies; it
does not establish cross-invocation negative evidence.

bad679d and dde9fda retain weak evidence in the existing
publisher checkpoint, backlog and acknowledgement path,
with downstream watch-shape validation before persistence.
c59de23 shares the existing eight-per-publisher-group weak
seed budget with observed/direct hints, not a new crawl
quota or admission lane. Existing strict metadata
candidates retain their separate priority; only normal
native video validation can publish crawl results. Per-host
diagnostics now expose sanitized failure stages and weak
candidate counts. No fixed publisher list, new index,
crawler, paid API, or arbitrary topic filtering.

46ceed2, ed688e6, c6387ef and e6f26d0 add regression cases
for ordinary sitemaps, duplicate explicit declarations,
checkpoint replay/acknowledgement and shared seed budget.
Executed six isolated local unittest cases in 0.007s
against reconstructed candidate selection and checkpoint
bookkeeping with simplified URL/robots fixtures. All six
passed. These were NOT the full repository tests or real
sitemap network requests. Latest measured corpus remains
978 public records across 22 domains, 1/26 nonempty queries.
Stage 1 incomplete; live sitemap yield and complete
integration verification pending. No merge, production
change, APK, bulk download or new owner Termux command.


### Preserve existing publisher video descriptions across snapshot boundary — 2026-12-16

Audited AGENTS, binding roadmap, replacement/release notes,
canonical node source, draft #161 at 8c197f2, latest complete
native log, Rust video metadata extraction/storage/export,
Python snapshot importer, lexical retrieval and relevance
ranker, semantic encoder and affected verification tests.
The actual latest run remains 76/78 tests passing with two
skipped; 978 searchable records and 1/26 nonempty queries.
It does not measure metadata completeness. The Rust node
already extracts and stores publisher descriptions, but its
primary-video export drops that field. The PostgreSQL bridge
and ranking currently use titles; this is a verified data
contract gap, not proof of the sole cause of empty results.

258cf34 exports existing video descriptions (up to 1024 UTF-8
bytes, not arbitrary body text) on the current admitted
primary-video snapshot format, without requiring a new
Tantivy index or changing freshness/admission. 93d2e94 adds
the existing Python importer 10 MiB byte limit to snapshot
serialization and a WARC-to-export multilingual regression.
38a0284 and 2fb6b37 add optional completeness counters for
the selected eligible records per shard, separately from
projection rejection counts; old snapshots lacking a
description remain valid. No duplicate database or ranker.
35227c1 adds a Python regression for malformed/oversize/
missing descriptions and selection by observation time.

Executed seven local unittest cases (0.001s) against a
manually copied description_status helper, covering legacy,
blank, multilingual, byte bounds, invalid type, NUL and
invalid Unicode. All passed. The new Rust WARC regression,
full Python projection regression and native integration
were not executed here; rustc/cargo/PostgreSQL unavailable.
Description export and measurement are implemented in source;
description persistence in PostgreSQL, lexical/semantic
recall and ranking are NOT implemented by this change.
Language metadata beyond Unicode description text is not
added. Next complete the serving schema and shared retrieval
contract, keeping title/episode constraints and freshness,
before testing quality. Old native binaries cannot export
the new field; updated binary build/re-export necessary at
consolidated verification, not requested from owner now.
No production write, merge, APK or new download. Stage 1
remains incomplete.


### Persist publisher descriptions in existing serving index — 2026-12-16

Audited AGENTS, roadmap, replacement/release notes, canonical
comparison (base 82857c2), draft #161 at 7fe23fc, latest complete
native log, migrations 090–092, snapshot importer and callers
(verification, lifecycle and live watch frontier), provider
admission, legacy imports, lexical/semantic retrieval contracts
and affected tests. Default-branch code search returned no
matches; audit of other writers was based on fetched relevant
modules, not a complete repository checkout.

444124c adds migration 093: nullable bounded video_description
on the existing serving table, appended to both existing
projection views without changing their predicates. b7e3bce
retains validated publisher text (1024 UTF-8 bytes maximum) in
the existing snapshot upsert, accepting both older eleven-field
live-watch rows and enriched twelve-field rows. Same-observation
legacy replay does not erase known metadata when key source
fields agree; an explicit empty description clears it; newer
observations replace or clear it; older observations and
cross-domain conflicts remain rejected. a989d1c allows an
otherwise identical record to fill missing description within
a shard. Observation remains the final tuple field.

33c909a, 16c8590 and c23384b clear stale descriptions in audited
provider replacement, definitive withdrawal and legacy import
paths. No new index, backend, provider requirement or admission
criteria. fc8becd updates regression coverage including a
disposable native PostgreSQL migration/upsert/view case.

Actually executed eight unittest fixtures in 0.086s in the
container, using manually copied normalization and import
functions and their actual upsert SQL with only bind-marker
translation against in-memory SQLite. All eight passed:
legacy enrichment, identical replay, old observation rejection,
newer missing metadata, explicit empty, changed title, domain
conflict, malformed metadata/row. This is a SQL behavior proxy,
NOT PostgreSQL execution. Native PostgreSQL/psycopg and Rust
toolchain unavailable; migration 093, actual projection views,
new native regression and full repository suite not executed.
No production or rehearsal database was modified.

Description persistence implemented in source; lexical and
semantic retrieval still title-only. Next integrate description
recall into the shared retrieval/ranking contract without
relaxing exact title, episode/number constraints or access
policy. No owner command, new download, merge, deployment or
APK. Last measured 978 public records, 22 domains and 1/26
nonempty queries unchanged. Stage 1 remains incomplete.


### Contextual lexical recall on the existing public index — 2026-12-16

Audited AGENTS, roadmap, release/replacement notes, draft
#161 at 1933985 (canonical base 82857c2), migrations 093,
the current shared search_index/relevance/rank contracts,
gateway cursor and personalization calls, and existing title,
CJK, expansion and episode regression cases. Latest measured
native corpus is still 978 public records, 22 domains and
1/26 nonempty queries; no new live quality measurement.

b69fe88 adds a contextual relevance tier to the existing
ranker. Every literal normalized query token must occur in
the title and/or trusted publisher description, with at
least one missing from title. Tier 28 ranks below full
title/concept/spelling matches and above optional semantic
tier 25; it may promote incomplete title matches. Internal
publisher text is removed from final ranked output. No
provider result gains this tier merely by claiming a
description. 48cd1b3 integrates retrieval into the same
public-index query, ordering title matches before context,
with bound parameters and existing page bounds. 443f20d adds
migration 094's partial GIN expression index on the existing
serving table; no new service or independent search index.
Existing strict projection, numbered/season/episode,
explicit full-work, CJK and suggestion routes remain
title-only. Context matching supports literal Unicode
tokens including Hindi and Urdu, not semantic translation
or fuzzy expansion inside descriptions.

05baffd and 0043615 add mocked SQL/ranking regression and
disposable native retrieval/pagination tests. c02d4b8 reports
description coverage on the actual public projection and
contextual eligibility/tier counts per evaluation query.
Executed seven isolated local unittest cases (0.003s) with
copied contextual helpers, tokenization and SQL construction,
fixture intent classifiers/expansion inputs and a mock
cursor. All passed; checks covered combined/description-only
matches, partial/substring rejection, internal-field
requirement, strict routes, multilingual tokens and SQL
parameter counts. These are not full repository tests,
PostgreSQL execution or end-to-end ranking verification.
Native PostgreSQL/psycopg and cargo unavailable here.
Migrations 093–094 and the new native regression remain
unexecuted; semantic encoder still title-only, context
recall for CJK and complex/structured intents not added.
Do not claim measured relevance or corpus growth. No
production writes, merge, APK, additional dataset download
or owner Termux command. Stage 1 remains incomplete.


### Publisher context in existing multilingual semantic retrieval — 2026-12-16

Audited AGENTS, binding roadmap, release/replacement notes,
draft #161 at 20fee99 (base 82857c2), canonical semantic
module, original semantic schema commit ce6e843, current
optional schema, both E5 runtimes, gateway and lifecycle
backfill callers and semantic regression cases.

e148831 updates the existing OPTIONAL semantic schema with
nullable source_description provenance, bounded to 1024 UTF-8
bytes. No mandatory vector extension or new vector table.
After mandatory migration 093, rerun this idempotent optional
schema if semantic retrieval is explicitly provisioned.
042a055 combines title and publisher description in the
existing E5 passage input (title first, maximum 512
characters; existing 128-token model limit retained).
Missing/empty descriptions preserve the title-only input.
Backfill selects changed title, description or model ID,
and checks source metadata again at write time. Recall
requires matching title and description provenance, current
admission and freshness, and the existing visibility view.
Existing title-only embeddings for NULL descriptions remain
valid; stale vectors with newly available descriptions
are excluded until refreshed. Existing numeric/episode
guards, rank fusion, model ID and batching bounds retained.

6aad5ea adds regression cases for Unicode passage bounds,
backfill parameters and recall provenance. Actually ran
/tmp/mobster_semantic_context_check.py in the local container:
six unittest cases passed (0.013s) with copied changed
functions, mock encoder/cursor and fixture search helpers.
No actual E5 inference, pgvector SQL execution or full
repository test was performed. Container inspection found
no psycopg, onnxruntime, sentence_transformers, pgserver
or cargo. The optional schema and mandatory migrations
093–094 remain unapplied. Real cross-language relevance,
threshold calibration, memory/latency, actual embedding
refresh and integrated verification remain pending.
Semantic retrieval remains disabled by default, no model
download or production flag change. Next add consolidated
evaluation of the actual lexical and optional semantic
serving paths on independently supplied queries, then
measure on native runtime. No production write, merge, APK
or owner command. Last measured corpus remains 978 public
records across 22 domains and 1/26 nonempty probes.


### Mixed-language and spelling tolerance improvements — 2026-12-16

Owner clarification: users often mix languages, transliteration and
misspellings in ordinary search phrases. Treat support as incremental
search intelligence, NOT a new core requirement or additional release
blocker. Do not amend AGENTS to impose such a requirement. The example
"AAI ko hindi translation kya hai aur iske maayne batao" should retain
AAI without guessing its expansion.

Audited AGENTS, roadmap, release/replacement notes, canonical comparison,
draft #161 at 92cdc3b, existing tokenization, lexical expansion,
contextual ranker, bound SQL, optional E5 and evaluation workload.
2f3f733 extends existing one-edit ASCII spelling recall from three
words to bounded mixed-script phrases (maximum 12 words, up to four
editable positions, 5–12 letter editable words). Other scripts remain
literal and quoted in the bound tsquery. Numeric intent, unsafe
lexemes and excess expansion are excluded. The original query stays
unchanged. This does not guarantee arbitrary spelling corrections;
"ophen" to "often" is two edits and is not solved by this lane.
32c7c30 and 022a630 reuse existing known concept groups across title
and description, assigning contextual alias matches tier 27 below
literal contextual matches at tier 28. All original concepts must
match; no arbitrary names or acronyms are translated. No new index
or provider, arbitrary translation API or language restriction.

7618198 adds eight separately reported mixed-language/typo diagnostic
queries, including the owner's AAI wording and an "ophen" example,
without using them for discovery or expanding the established
26-query structural gate. Operator workloads remain unchanged.
80746a4, 4d0a15b and fcbd21a add regression cases.

Executed eight local unittest cases against the complete fetched
video_query_expansion.py staged at /tmp/mobster-language-check;
git hash-object exactly matched GitHub blob
5201b2b36cdfb9ba34107baa97dd51000a692d88. All eight passed
in 0.004 seconds, including mixed script, one edit, missing
concept, known aliases, numeric/unsafe inputs, expansion bounds,
short acronym and the negative two-edit control. Actual PostgreSQL
tsquery behavior, contextual ranking integration, E5 inference and
full repository suite were not run. No additional native test
or production write, merge, dataset or model download, APK.
Latest measured 978 public records, 22 domains and 1/26 nonempty
queries unchanged. Combined lexical/semantic evaluation still
requires native execution and a provisioned local model.


### Optional lexical / semantic component comparison — 2026-12-16

Audited AGENTS, roadmap, release/replacement notes, canonical
comparison (base 82857c2), draft #161 at 34fdf94, current
independent verifier, gateway lane allocation, semantic module
and optional schema. Existing verifier only measures lexical
retrieval. 994d61d adds explicitly requested --semantic-evaluation:
reuse configured local E5 and existing pgvector optional schema
in the disposable native PostgreSQL instance, bounded backfill
(default 64 batches of 16; soft 180 seconds, configurable within
100 batches/600 seconds), count current public embeddings and
compare semantic and fused top ten against lexical results.
Preserve raw lexical candidates when invoking the existing
ranker so contextual evidence is not lost. Report added unique
identities, recovered empty queries, per-query comparison time
and unavailable status. No new discovery seeds, model downloads,
provider calls, user settings, or runtime search implementation.
f4e4073 and ce223fe isolate optional SQL errors and statement
timeouts from lexical checks. The mandatory lexical structural
gate and separate non-gating mixed-language diagnostics remain
unchanged. This is a component comparison using up to ten
candidates from each lane, NOT actual gateway page allocation,
latency, relevance judgments or release verification.

c688278 adds three repository regression cases. Executed seven
local unittest cases in 0.011 seconds using copied current
prepare_semantic and semantic_comparison helpers, mocked
configuration, database/encoder retrieval and a fixture ranker:
missing configuration, bounded backfill, setup failure, raw
context preservation, empty-query recovery, identity dedup and
optional recall failure. All passed. This does not execute the
actual E5 encoder, PostgreSQL, pgvector, full ranker or main
verifier. Container check confirmed no postgres, cargo, psycopg,
onnxruntime, sentence_transformers or pgserver. Mandatory
migrations 093–094 and the optional schema remain unapplied.
Latest real measured result remains 978 public records/22 domains
and 1/26 original probes. Next consolidate native tests and
re-export richer metadata from retained data before another
live discovery run. Optional model absence is not a new core
requirement. No owner command, production changes, merge, APK,
dataset or model download in this iteration.


### Consolidated native verification checkpoint

Reviewed draft #161 at 1b0e068, AGENTS, the binding roadmap,
release/replacement notes, actual snapshot export implementation,
existing index schema check, verifier, sitemap checkpoint and
affected test modules. The current container has no cargo,
rustc, postgres, initdb, DuckDB or psycopg, ONNX or E5 runtime;
GitHub DNS still fails. The owner's previous successful offline
Rust test/build command and complete native rehearsal log establish
the existing Termux target and retained corpus locations.

Re-executed five focused unittest assertions locally against
the staged complete query expansion module, whose git hash-object
matches current GitHub blob 5201b2b36cdfb9ba34107baa97dd51000a692d88:
mixed-script one-edit recall, retention of other terms, numeric
guard, cross-language aliases and negative two-edit control.
Five passed in 0.001s. This is not the full repository suite.

The next single native checkpoint must run the affected Python
suites and offline Rust tests/build, export descriptions from an
isolated copy of the retained primary Tantivy index (existing
description field; no need to recrawl or download), and evaluate
with the same two historical snapshots and previous primary
baseline in disposable PostgreSQL. Optional semantic comparison
can run only with already configured local artifacts and pgvector;
its absence does not block lexical verification. The copy must
be made from a quiescent index. No original corpus rebuild,
production mutation, merge, APK or bulk download. Native
results are not yet available and the latest measured baseline
remains 978 records, 22 domains, 1/26 nonempty original probes.


### Consolidated offline metadata verification result — 2026-12-16

Owner supplied mobster-metadata-verification.log, inspected directly in full.
Fast-forward 090e138..12b520c. Python affected suites: 144 tests passed
in 16.526 seconds, no skips or failures. Rust: 234 passed, zero failures,
6.89 seconds; test compile 34.86s and debug build 25.43s successful.
Both exit statuses zero. Actual native description upsert/view regression
and contextual retrieval/pagination regression passed, as did Rust WARC
description export regression. PostgreSQL Asia/Kolkata timezone warning
fell back to UTC; explicit database locale C.UTF-8 and UTF8 verified.
Rust emitted nonfatal unused/deprecated/dead-code warnings.

Offline re-export: 215 raw primary records, 214 eligible identities,
all overlapping the prior 214, no new identities or reobservations.
Two historical snapshots add 797 raw rows. Combined 1012 raw, 1002
eligible within shards, 10 nonspecific metadata rejections, 978 unique
public records across 22 domains. 168 eligible shard records contain
publisher descriptions, 834 lack them. Actual public projection has
168/978 descriptions (17.18%). No network acquisition or production
modification. Exact title controls 20/20 retrieved and ranked.

Smoke 1/10, complex 0/16, additional mixed-language diagnostics 0/8.
Across 34 queries, only Blender returned candidates (10, all historical
snapshot membership); all 33 other queries had zero retrieved candidates.
Zero contextual-tier results. Semantic setup not_configured; 0/34
comparisons completed, so no semantic effectiveness measurement.
Mean retrieval/ranking 32.08ms over 34 queries; recomputed same original
26-query workload 31.98ms versus previous 10.63ms, approximately 3x.
This is local component timing, not gateway latency; no execution-plan
profiling or repeated controlled benchmark to isolate the cause.
Structural gate remains 1/26, false; topical relevance unverified,
release false. Mixed-language probes and optional model remain non-gating.

Metadata export, persistence and fixture contextual retrieval now have
native verification, but no broad real-corpus coverage gain. Stage 1
remains incomplete. Prioritize independently discovered corpus diversity
and demand-driven discovery evidence; separately inspect contextual
SQL execution plans and compare same-workload latency before optimizing.
Do not infer that all missing queries are absent from the corpus solely
from zero returned candidates. No new owner command, production changes,
merge, runtime patch, APK, model or dataset download in this log review.


### Connect ordinary sitemap discovery to recurring backend and demand scheduling — 2026-12-16

Audited AGENTS, roadmap, replacement/release notes, draft #161 at
ede793a (base 82857c2), latest native verification, WSGI gateway,
demand worker, provider adapters, coarse gap telemetry, existing
open-web bootstrap, backend sitemap runner, watch queue and
affected tests. Ordinary sitemap hints were wired into the
local lifecycle but not the backend recurring sitemap runner.
a94e913 connects the existing harvester callback to the runner.
Within the existing fenced lease transaction, queue at most
24 unique same-origin weak watch hints via the existing
PostgreSQL watch frontier, subject to existing origin permission,
URL policy, watch budget and live validation. No direct video
admission from a URL-shaped hint. Excess hints are not promised
durable retention by this backend path; existing refresh may
revisit them. The local lifecycle checkpoint/backlog is unchanged.

31e0d60 and 1747be2 align local demand validation selection
with the application's public projection rather than the strict
general view, preserving the strict view for its callers.
Skip records already publicly visible and explicit blocked/
restricted records. Count successfully queued local work as
partial progress even when all external providers are absent or
unavailable. No new privacy policy, query provider, source,
category restriction, migration, or change to public admission.

8b00f90, 3336bb3 and 3bf4daf add mocked lease/queue and native
public demand regression cases. Actually executed five unittest
cases in 0.009 seconds in /tmp/mobster-demand-check/check.py
against manually copied finish/run_round functions and fixture
URL predicates, mock database and queue. All passed: dedup/same
origin, 24-hint bound, lost lease, callback integration, failed
harvest isolation. This did not execute real PostgreSQL, actual
watch validation, the demand native regressions, or any live
provider or sitemap. Last native run remains 378 passing tests
at 12b520c, not verification of these new commits. No actual
corpus growth measured: 978 public videos/22 domains/1 of 26
original probes. Next focus independent acquisition yield and
actual demand-path outcomes, plus latency diagnosis, not more
speculative ranking enhancements. No new owner command,
production write, merge, APK, model or dataset download.


### Independent acquisition diversity and retrieval latency instrumentation — 2026-12-16

Audited AGENTS, roadmap, replacement/release notes, draft #161 at
1acbc75, last native result, publisher inventory/scheduling, lifecycle,
seed merge, ingestion, CDX rotation, shared search_index and verifier.
The consolidated verifier previously hard-disabled WAT/CDX, even
though the existing lifecycle supports them. d676216 and 3d60090
allow explicit bounded WAT and global CDX acquisition alongside
cached candidate inputs (or as an independent input), without
requiring a new Parquet partition or external catalogue provider.
The verifier selects the existing global CDX sampler rather than
the fixed-prefix rotation. Previously persisted CDX pending hints
remain eligible; this does not assert all historical hints were
globally sampled. Collection IDs validated before lifecycle entry.
Default acquisition unchanged; snapshot-only mode rejects network
acquisition options. No runtime search/production change.

The same verifier now optionally traces the actual shared SQL
statement with its bound parameters and measures SQL execute/fetch,
non-SQL retrieval, and ranking separately. Up to twelve estimated
EXPLAIN JSON plans per run record node types, index names and
planner cost/row estimates without printing SQL or bind values.
Plans are not EXPLAIN ANALYZE, and plan-only work is outside the
reported retrieval latency. Native planner evidence is still
needed before selecting an optimization for the observed 3x
regression. No alternate ranker or index introduced.

3c04fb5 adds regression tests for tracing, failures and lifecycle
wiring. Executed /tmp/mobster_retrieval_trace_check.py: six local
unittest cases, all passed in 0.009s, against copied RetrievalTrace
and explain_retrieval functions with mocked cursors and plan data.
Actual PostgreSQL plans, native integration and real WAT/CDX yield
were not tested; container lacks cargo, postgres and psycopg.
Last measured corpus remains 978 videos/22 domains, 1/26 nonempty,
31.98ms on the original 26-query workload. No live acquisition
performed, no owner command, new bulk download, production write,
merge or APK. Stage 1 remains incomplete.


### Fair admission of independent weak discovery sources — 2026-12-16

Audited AGENTS, binding roadmap, release/replacement notes, draft
#161 at 8c0f067, lifecycle origin selection, CDX pending/acknowledgement,
sitemap backlog, reviewed link promotion, direct-hint suppression,
merge_seeds and existing ingestion budgets. Identified a deterministic
starvation case: observed links and ordinary sitemap hints are processed
before CDX and direct URLs, and can consume every weak slot in a group.

6c76b6a and 37fd27c round-robin eligible weak candidates by source within
each publisher group. The existing eight unique weak seeds per group per
cycle and global 10000 seed limit remain unchanged, with metadata-backed
priority, exact-origin scope, validation and host interleaving preserved.
Unused source slots are reused. Cross-source duplicates do not consume
extra slots. Per-source queues retain at most eight distinct candidates
per group. Cycle summary records offered, selected and acknowledged URL
counts for observed links, ordinary sitemaps, CDX, direct hints, WAT and
video sitemaps; counts can overlap and must not be summed as distinct
coverage. Acknowledgement is frontier persistence, not video publication.

537c56c adds three repository regressions. Actually ran
/tmp/mobster_source_fairness_check.py using the copied changed merge_seeds
body and simplified URL predicates: six unittest cases passed in 0.142s,
including 1000 randomized overlapping-source workloads, exact-origin
boundary, alias budget, idle slot reuse and metadata priority.
This is not a full checkout or native integration test. Actual crawl
yield, retry behavior and PostgreSQL latency remain unmeasured in this
iteration. No live requests, production writes, merge, model or dataset
download, APK, or new owner command. Last measured native baseline
remains 978 public records across 22 domains, 1/26 nonempty original
queries. Stage 1 remains incomplete.


### Milestone discipline correction — 2026-12-16

Owner asked whether work follows the roadmap or an endless improvement
loop. Re-audited current head e9995df, AGENTS and release/replacement
documents and directly parsed the complete native metadata and prior
consolidated acquisition logs. Real acquisition grew the combined corpus
from 944 to 978 but the metadata replay left coverage unchanged. Existing
436 ready / 719 pending depth-zero jobs are the prior acquisition's
recorded state, not a live queue measurement. Test counts and hints are
not milestones. This turn changes the current checkpoint above rather
than adding more runtime improvements. Rechecked local environment:
cargo/rustc/postgres/initdb/duckdb and psycopg/pgserver/onnxruntime absent;
direct DNS for GitHub and data.commoncrawl.org fails. The retained native
corpus exists on owner's device, not this container. No native run or
new coverage can be honestly claimed here. Next single native checkpoint
is required for real Stage 1 evidence, with no paid infrastructure,
production writes, merge, APK or bulk partition download.


### Stage 1 native acquisition and retrieval plan evidence — 2026-12-16

Directly inspected owner log mobster-stage1-verification.log at 242309e.
Git fast-forward succeeded despite 408 pack index warnings; repository
integrity has not been verified. All 110 Python tests passed in 17.643s.
No Rust rebuild in this run; existing binary reused. Cached partition
001 supplemented by 2954 URLs, 13424 distinct input hints across four
committed local files and explicit input. Global CDX four strata sampled
with zero candidates; WAT unavailable (OSError). No new partition.
Two cycles registered 144 then 156 origins; 404 then 329 acknowledged
combined seeds. Three crawl rounds processed 150/150/110 jobs and
archived 116/119/0, respectively. The final round had widespread DNS
failures, and the final depth-zero frontier had 0 ready, 1198 pending,
1881 done, zero failed. These are historical observations, not live
queue state. Do not bypass publisher backoff or infer permanent failure.
Final primary snapshot: snapshot-1797434711260997635, 257 raw, 256
eligible identities (+42 vs 214, 3 reobserved, two new indexed domains
with eight identities). Combined with historical snapshots: 1054 raw,
1044 eligible within shards, 1020 unique public across 24 domains,
199 with descriptions. Controls 20/20; original probes 1/26, additional
mixed-language diagnostics 0/8. Only historical matches, zero primary
matches; release false. No production modification.

Mean original workload 39.49ms; all 34 probes 39.04ms. SQL execute/fetch
mean 36.04ms, non-SQL retrieval 2.91ms, ranking 0.085ms over all 34.
First twelve estimated plans used freshness and safety indexes but
neither title nor context GIN index. This is planner evidence, not
EXPLAIN ANALYZE or proof of why any particular index was omitted.
The verifier had not explicitly collected planner statistics after
bulk loading the fresh disposable database. 8e8cb45 adds ANALYZE of
the three relevant tables after committing the import, before
evaluation; no production SQL/ranking change. Actual planner impact
and native test of this new change remain unverified.

Owner requested installation of missing dependencies. Attempted apt-get
update with bounded timeouts and pip install pgserver/psycopg-binary;
Debian DNS failure and no available pip distribution. DNS lookup also
failed for github.com, data.commoncrawl.org, pypi.org and static.rust-lang.org.
No toolchain installed. No new native run, user command, production write,
merge, APK or bulk download this turn. Stage 1 remains incomplete.


### Correct local WAT acquisition breadth and source failure handling

Audited current PR head e183615, AGENTS, roadmap/replacement/release
documents, latest complete native log and actual WAT/CDX/lifecycle source.
The local lifecycle's default WAT callback used a single file even
though the existing sampler supports eight distinct files. Latest
WAT acquisition failed; its precise failure cause is not established.
949b65d activates the existing eight-prefix maximum in the local
operator lifecycle (up to 16 MiB WAT payload, plus existing bounded
catalogue/manifest reads). Backend default remains one file.
97b01f2 stops additional archive file reads on shared DNS failure,
429/503 or an explicit Retry-After header. Ordinary per-file failures
still permit successful partial samples. Source-wide failure discards
uncommitted partial hints from that invocation; prior acknowledged
frontier work remains untouched. The local checkpoint persists the
longer of its 1800-second failure delay and server Retry-After; no
retry bypass. Regression tests added in f8b2b45 and 465e867.

Actually executed seven focused unittest cases in
/tmp/mobster_wat_checkpoint_check.py (0.002s), using the copied sample
function and changed checkpoint delay branch with mocked read/hint
helpers. All passed: direct/wrapped DNS failure, throttling, partial
timeout, ordinary HTTP failure, all-timeout behavior, numeric/date
Retry-After, and default minimum failure delay. This is not full
repository execution or live WAT acquisition. Rechecked local environment:
cargo, rustc, postgres, initdb, psycopg, pgserver, duckdb unavailable;
DNS for GitHub, PyPI and data.commoncrawl.org fails. No live requests
or actual coverage gain verified. No production write, merge, APK,
new bulk download, owner command or stage transition.


### Hosted native acquisition — Buildkite #5 (2026-12-17 IST)

Buildkite private manual-only pipeline mobster-stage-1-verification,
fixed commit 05da8a7a55545ebcf961e656a60c0f6bf5c66f00, linux-small agent.
Build #5 passed; native debug compilation completed in 46.07s with seven
nonfatal warnings. Generated an absent Cargo.lock in the isolated checkout,
compiled with --locked and preserved the lockfile as an artifact. No tracked
source change. Actual DNS and publisher HTTP requests succeeded; one
publisher deferred under existing policy. Lifecycle reported cycle status
ok, WAT 12, CDX 0, 64 weak sitemap candidates, 20 acknowledged seeds,
17 processed, 16 archived and general-indexed, 13 primary records
exported and eligible within one shard; all 13 had descriptions. No
PostgreSQL projection applied, no query evaluation, no native test suite
run, no retained Termux corpus loaded. Local dataset supplement reported
unavailable and dataset status disabled. Raw acquisition includes adult
URLs; existing admission policies are unchanged and safety not certified.

Five artifacts uploaded successfully, including acquisition.log,
cargo-build.log, generated Cargo.lock and checkpoint.tar.gz (889797 bytes).
The checkpoint was not yet restored or inspected, and results must not be
summed with historical serving coverage. Buildkite runtime proves the
prior environment constraint can be bypassed through an independent
hosted executor, not that Stage 1 is complete. Keep manual-only execution,
no production writes, merge, APK, paid activation or new user commands.
Build evidence: https://buildkite.com/inzy/mobster-stage-1-verification/builds/5

### Hosted checkpoint restoration and actual acquisition growth — Buildkite #6 (2026-12-17 IST)

At 93a1a1e, manual private linux-small build #6 passed (150.1 seconds
from job start to finish). Both previously uploaded checkpoint and
Cargo.lock matched recorded SHA-1; safe bounded extraction and SQLite
quick_check on frontier and publisher registry succeeded. Source
frontier 16 done / 4 queued; four outstanding WAT hints and active
persisted cooldown verified. Reused exact lockfile with cargo --locked.
Native build and actual open-web cycle succeeded, no hand-entered
publishers, no fresh-start substitution. No new runtime source changes.

One crawl round, limit 100 pages/120 seconds: 100 processed, 99 archived,
97 general-indexed in 53 seconds; 222 seed acknowledgements including
200 video sitemap, 5 ordinary sitemap, 17 observed links. Seven nominated
hosts, 257 sitemap candidates (57 ordinary weak), CDX zero, no eligible WAT
hints for this cycle and no fresh WAT sample. Snapshot
snapshot-1797447908251577279: 81 raw and projection-eligible rows,
all with descriptions. Existing compare_snapshots utility: 13 baseline
identities, 81 current, 68 new, 13 overlap, zero reobserved, three new
snapshot domains (two local news publishers and YouTube), 56 identities
on the new domains. Do not infer 68 public serving additions or independent
source diversity from these counts. Final frontier 123 ready / 127
pending / 115 done / zero failed. Six private artifacts finished;
checkpoint-next.tar.gz 4111016 bytes, SHA-1
0494f43ee395cc7377e1508abdf7ab3bda62f573, source build UUID
01a2803c-c9a1-46cb-a15a-8199713d5b90. No DB applied or queries tested.
Native full regression suite, real coverage against retained corpus,
and Stage 1 breadth remain outstanding. No paid upgrade, no production
changes, merge, APK or Termux work requested.
Build evidence: https://buildkite.com/inzy/mobster-stage-1-verification/builds/6


### Hosted snapshot-only PostgreSQL measurement — Buildkite #7 (2026-12-17 IST)

At 71cb100, build #7 on the existing private manual linux-small agent
passed in 31.8 seconds after agent start. Downloaded build #6 checkpoint,
verified its SHA-1, safely extracted only the two immutable snapshot
exports, copied existing backend and tools into a disposable work area.
Provisioned PostgreSQL 16 and Python dependencies; ran the existing
verify_independent_search.py as non-root with a scrubbed environment,
Unix-socket-only disposable database, snapshot-only and retrieval-profile
options, and no Rust rebuild, production credentials or new crawling.
Migration readiness verified by the verifier; C.UTF-8 and UTF8.
81 raw eligible rows, 81 unique database documents, 81 public projection
records in five domains; all 81 descriptions present. Prior comparison
13 identities, 68 new and 13 retained. Planner statistics explicitly
analyzed. Five of five per-domain title controls retrieved and ranked.

All 34 queries retrieved zero candidates: smoke 0/10, synthetic intent
0/16, optional mixed-language 0/8. Mean original 26-query workload
2.06ms; all 34 2.18ms, SQL phase 1.94ms, non-SQL retrieval 0.24ms,
rank rounded 0ms. First 12 estimated plans used sequential scans,
none used indexes; no EXPLAIN ANALYZE. Tiny corpus and empty results
are not comparable to historical 1020-record workload. No relevance
judgment, structural pass false, release false. Verifier exit status 3
was recorded separately from successful execution of the measurement
job; this is not a passing coverage gate. Four private verification
artifacts finished, including verification.log and verification-summary.json.
The build #6 full checkpoint remains the next durable acquisition
source. No production database application, merge, paid activation,
APK, or Termux request. Stage 1 remains incomplete. Real acquisition
diversity is the priority; do not tune ranking or jump stages based
on exact controls alone.
Build evidence: https://buildkite.com/inzy/mobster-stage-1-verification/builds/7


### Owner correction — demand-triggered live verification (2026-12-17 IST)

Audit: AGENTS, binding roadmap, replacement/release notes, active PR #161
changed-file inventory, SearchGateway first-page dispatch, WSGI public-index
wiring, Discovery budget and worker, watch frontier and publisher registry,
watch observation and admission, Google/Brave/Tavily adapters, and existing
native tests/verifier. The prior hosted work tested autonomous background
acquisition and snapshot replay but not actual search-triggered gateway
behavior. Do not treat that as the primary user-visible milestone.

c9042d8 preserves Google structured VideoObject PageMap hints for valid
nonstandard publisher watch URLs, without direct admission from search
results; existing URL/privacy/navigation checks remain mandatory.
6f3393a separates independently validated public metadata from explicit
reuse-license requirement in the public lane; strict screening continues
to require the existing evidence. 858a795 routes these verified per-hit
candidates through the existing origin nomination/queue, respects explicit
publisher decisions before immediate fetch and existing YouTube HTML
restriction, and permits clean maintenance shutdown for native tests.
44e26b7 adds regressions: structured hint, invalid URL, license-free public
listing, strict admission preserved, automatic registry/frontier and public
projection without general-audience certification. 3a63da6 upgrades existing
verify_real_discovery.py to drive the actual SearchGateway WSGI request
and progressive polling with the real Discovery worker on an empty
disposable PostgreSQL DB. No new index, crawler, queue, category restriction
or provider requirement. No production mutation.

Buildkite #8 passed 50 native demand and provider-admission tests,
then ran five real free-provider queries, initially zero matches and
first responses empty, no operator seed or mocked live response:
ocean currents 5.033s, python tutorials 9.037s, classical music
11.046s, cricket 5.024s, shah rukh khan 5.021s; each acquired a
source-page result through the gateway. Ten real provider calls;
Archive and Sepia only. Background WAT automatically nominated one
origin and queued four jobs. At final query response nine unique
public projection rows; no final post-cleanup total. Mean first
verified result time 7.03s. All 5 queries returned nonempty but
no judged relevance/full long-tail workload, no production deployment,
no release pass. Existing Google adapter was fixture-tested, not
live-tested: official Custom Search JSON API is closed to new customers
and existing customers must transition by January 1, 2027. See
https://developers.google.com/custom-search/v1/overview and
https://developers.google.com/search/docs/essentials/spam-policies.
Use only authorized access and free quota; do not scrape Google results
without permission or invent a working credential. Prior snapshot #6
remains available for background acquisition; production unchanged.
Build evidence: https://buildkite.com/inzy/mobster-stage-1-verification/builds/8


### Stage 1 — public publisher metadata formats (2026-12-17 IST)

Hosted #13 at e0a38a6 passed 69 focused native tests; an empty disposable
index returned one actual ranked YouTube source-page result for the query
"python tutorials in hindi" (first response 2.991 s, 1 visible record and
1 domain). General web hints via anonymous Firecrawl, not Sepia or Archive;
9 hints, 7 relevant, 1 ordinary crawlable; WAT found 16 shape-only hints,
6 newly nominated origins and 12 jobs, no second observed serving domain.
No release pass. Build: https://buildkite.com/inzy/mobster-stage-1-verification/builds/13

The previous registered oEmbed validation was only on the non-HTML provider
lane. Existing durable watch workers now also recognize unambiguous canonical
primary-video Open Graph metadata, or independently verify a registered
same-origin oEmbed API after inconclusive public HTML. Both are public
metadata-only, preserve existing human/blocked decisions via the shared
admission path, store provenance and leave unknown duration unset. No
network fetch of player or thumbnail, HTML execution, manual source list,
new queue or index. Explicit opt-outs/access restrictions and robots remain
binding; strict screening does not use these alternatives. Cached published
registry is optional and failures do not prevent HTML validation. Tests
cover previously unseen publishers, opaque URLs, conflicting/nonvideo
signals and the existing PostgreSQL demand/frontier/projection. Broader
live workload scheduled on the existing isolated Buildkite pipeline;
actual outcome to be recorded separately. Stage 1 remains active.

Hosted #14 at 2e99204: 71/71 focused native tests passed (2.040 s).
Three real cold-index queries used anonymous web hints only: Hindi Python
1 result in 3.013 s (YouTube); ocean currents documentary 0 results after
25.096 s (5 ranked hints, 4 domains, three queued; PBS robots denial and
other pages inconclusive); independent animated short films 0 after 5.035 s
(9 returned hints, ALL removed by serving-rank filtering before crawl).
1/3 nonempty, one serving publisher, 9 automatically nominated origins,
18 durable jobs at final query, 1001 raw documents but only 1 public
visible. Raw snapshot growth is not searchable coverage. #14 job exited 0
because measurement executed; live coverage and release gates false.
https://buildkite.com/inzy/mobster-stage-1-verification/builds/14

Fix the last failure mode within Stage 1: keep strong ranked hints first,
then add a bounded shortlist of independent, weaker web nominations when
title-based serving relevance is missing. Prioritize publishers not already
represented, then topic overlap, one extra candidate per publisher and six
extra candidates maximum. No weaker hint enters the index directly; the
original publisher must establish real video metadata, and normal serving
relevance remains unchanged. Strict screening and catalogue behavior are
unchanged. Targeted native and live regression to follow.

Hosted #15 at 7fa2f6b: 72/72 native tests passed in 1.836 s, including
new regression proving weaker titles can nominate unseen origins while
only independently observed titles become searchable. Live repeat of
"independent animated short films" from an empty disposable index:
9 hints across Vimeo, Cartoon Brew and YouTube, 0 strong title matches,
3 shortlisted by new code, 2 demand jobs enqueued. Vimeo robots denied,
Cartoon Brew transport exclusion, YouTube publisher JSON lacked eligible
metadata; no verified serving result after 26.816 s. WAT 14 weak hints,
4 additional origins and 10 jobs; final measured 6 origins, 12 durable
jobs, 12 topical hints, 8 withdrawals and 4 pending, 0 search documents
and 0 public serving domains. Job succeeded in measuring; coverage and
release gates false. No seeded content, new authority, or production
mutation. https://buildkite.com/inzy/mobster-stage-1-verification/builds/15

Next Stage 1 blocker: improve authorized public discovery source yield and
transport/metadata eligibility (distinguish explicit opt-outs from benign
headers, preserve denials; no bypass); continue actual gateway checks on
independent natural workloads. Google lane still not live verified. Do not
present successful scheduling or native fixtures as broad search coverage.


### Stage 1 — actual publisher transport and primary schema repair

Audit of active PR #161 at 1d7bd52 and canonical baseline 82857c2 found
three independent live-path gaps: any percent escape in an applicable
robots rule globally denied unrelated unencoded URLs; the transport
rejected even explicitly unrestricted X-Robots-Tag values; valid primary
schema videos had to duplicate Open Graph, canonical, explicit free-access
and duration fields. The latter requirement was stricter than the existing
public OG/oEmbed lanes. Correct the transport to normalize valid unreserved
ASCII escapes in robots patterns per RFC 9309/3986, keep encoded reserved
bytes literal, reject malformed escapes and retain the existing conservative
no-encoded-request policy. Recognize only unrestricted robots response
headers; explicit restrictions, unknown directives, cache privacy and all
DNS/TLS/robots checks remain binding. Log only the exclusion category and
host. No bypass of access controls or paid access.

Public video metadata can now establish primary identity through exact
publisher VideoObject.mainEntityOfPage or page mainEntity evidence, or
explicit primary-video Open Graph with a matching canonical/og:url.
Conflicting identity, article/multiple-video evidence and explicit access
or retention restrictions remain rejected. Missing duration is unknown;
unknown accessibility is metadata-only, not an access/reuse grant. Strict
admission behavior is preserved. Permanent 301/308 watch moves can nominate
one new destination through the original durable demand frontier; do not
follow redirects at the network layer or serve the old URL. Independently
check destination robots, HTTPS/URL policy, origin leases and video evidence.
Temporary, private, denied, unsafe and tokenized redirect targets stay
excluded. No static publisher additions, manual indexing, new crawler or
serving-ranker changes. Reference: https://www.rfc-editor.org/rfc/rfc9309
and https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag.
Build #16 at e4b4e78 failed one new robots regression (obsolete global
percent-rule rejection remained); corrected at 3bb0069. Build #17 passed
89/89 focused native tests, including sitemap transport, exact primary
schema and permanent-move durable frontier regressions. Two live web-only
queries from empty disposable PostgreSQL returned zero serving videos:
independent animated short films 26.844s; marine biology lectures 26.215s.
First query: 9 hints, 3 shortlisted, 2 demand jobs, 6 origins/12 total jobs.
Vimeo now passed robots policy but returned cache privacy headers, as did
Cartoon Brew and Rediff. Second query: 8 hints, 7 strong, 3 ordinary jobs,
Alison and Coursera cache privacy, PBS LearningMedia inconclusive; final
9 origins, 15 jobs (10 withdrawn/5 retry), 0 raw and public documents.
No denials bypassed. The job measured successfully; release and coverage
gates false. https://buildkite.com/inzy/mobster-stage-1-verification/builds/17
Stage 1 active.


### Stage 1 — connect live verified video descriptions to contextual index

Existing snapshot ingestion preserves publisher-authored video descriptions
for contextual retrieval, but the live watch/public API paths discarded
these fields and public upserts cleared the existing column. Retain only
bounded descriptions from independently verified primary schema/OG/API
metadata through the existing video_description column and contextual
ranker. No provider search snippets or query words copied as publisher
metadata. The oEmbed-only lane previously discarded a valid independently
verified video when its title did not satisfy the submitted query; retain
that actual metadata just as the durable watch queue does. The shared
serving ranker still decides relevance; unrelated records do not become
search results. Check explicit source decisions again under transaction
before persisting. No new index, migration, ranker, publisher list, or
serving relevance relaxation. Tests cover query title/description context
and prevent hint leakage. Live repeat of previously empty workload planned.


### Stage 1 — discovery-only public document paths (2026-12-17 IST)

Build #18 at 1691626: 91/91 native regressions passed. Live repeat
"independent animated short films" 26.780s: 9 independent URL hints, 3
shortlisted, 2 demand jobs; 6 nominated origins, 12 durable jobs (6 withdrawn,
6 pending). The original publisher JSON independently verified and indexed
1 real primary video but normal serving relevance rejected it for the
submitted query. 1 public metadata record/1 domain, 0 relevant results.
No release or coverage pass. Build #18 passed measurement, not search
coverage: https://buildkite.com/inzy/mobster-stage-1-verification/builds/18.

Audit of AGENTS/roadmap, replacement and release docs, PR #161 at 1691626,
source adapters, demand selection, original watch/frontier/registry policy,
projection/ranker and #18 logs: general web returned document and directory
URLs were discarded by the video-only row/URL policy before any discovery
could occur. A document may point to independently hosted actual videos.
Keep this as a separate *hint type*, not a serving content type. Nominate
up to four extra distinct public landing origins per search response after
video candidates, only in the public metadata lane, into the existing
origin and watch job queue. URL structure is the same HTTPS, no-query,
no-credential, no-file, non-private policy. Explicit source, robots, header
and privacy denials remain binding. The existing one-hop demand expansion
uses bounded hyperlink/explicit VideoObject.url/mainEntityOfPage candidates
and independently validates each child; never fetch an embed, stream or
thumbnail as a child, never admit the document itself or copy provider
snippets to the index. No new queues, migrations, fixed publisher list,
manual video seeds or relaxed serving relevance. Strict screening skips
document nominations. Google structured URL adapter can nominate these
when authorized; no live Google credentials or paid access. Optional
Mwmbl/Marginalia API terms were reviewed; no new noncommercial-licensed
search-result dependency added. Sources: https://developer.mwmbl.org/terms/
and https://about.marginalia-search.com/article/api/.
Local regression on the actual PR source exposed a root path issue: allow
both empty root and `/` in discovery-only URL validation. Corrected and
added coverage for both forms. 22/22 runnable WatchTests passed (fixture
transport, including landing discovery and opt-outs); one pre-existing
privacy-keyword test could not execute because wordfreq is unavailable in
this executor. PostgreSQL and live publisher validation remain unverified
for this commit. Hosted Buildkite usage was approximately 2,730 Linux
AMD64 vCPU-minutes; account trial/billing allowance could not be verified,
so no additional potentially paid build was started. Prior live #18
measurements remain the latest evidence. Stage 1 active.

### Hostinger scheduling integration (2026-12-18 IST)

Owner authorized using the existing Hostinger hosting account without new
spend. Original Hostinger connector confirmed active Starter V3 shared
hosting, zero VPS instances, zero existing account cron jobs, and SSH off.
Do not enable SSH, touch the existing websites, buy hosting, or attempt to
run unsupported persistent Python/Rust workers on shared hosting.

Audit of current PR #161 at 92efe22, canonical 82857c2, current release
and replacement docs, WSGI gateway, Discovery.maintain/scan, durable
watch queue, provider-budget coordination, Rust routes and existing
video_worker: maintenance starts lazily after a real search. Hostinger's
cron can serve as an external clock, but not as the actual crawler or
a guaranteed always-on runtime. Implement opt-in, bodyless authenticated
POST /internal/video-maintenance using a separate 256-bit secret and the
existing atomic PostgreSQL budget (one accepted wake per hour globally).
The trigger wakes the same existing maintenance worker, which owns
WAT discovery, watch jobs, expiry, renewals and sitemap rounds. No
manual query, provider list, second queue, crawler, database, ranker
or keepalive ping. Acceptance (202) only means scheduled; it cannot
certify completed work or broader search coverage. Repeated/invalid
requests are rejected without starting work. The route defaults off
without a valid token and enabled search gateway. Deploy only after
the existing release gates; no production or Hostinger writes yet.
An initial schedule of one real maintenance wake every two hours is
proposed, not installed. Use a private secret configuration outside web
roots and cron commands; never transmit secrets in URL parameters or
commit them. Do not assume Render free hosting or shared hosting
delivers persistent/background-crawler capacity. Verify observed
frontier progress before activation; no artificial traffic to prevent
idle shutdown.

Actual local verification: 29 runnable focused tests passed (23 WatchTests
including mocked wake reservation, six trigger HTTP tests); one added
native PostgreSQL cross-instance cooldown test skipped because the native
runtime/driver is unavailable. One pre-existing wordfreq-dependent privacy
test excluded due to unavailable dependency. Python syntax compilation
passed. The exact existing atomic reservation SQL passed read-only EXPLAIN
against the Neon rehearsal branch at schema 092; no records written. Live
Hostinger cron, actual backend wake and fresh publisher coverage remain
unverified. This is auxiliary infrastructure work, not Stage 1 completion.

### Rehearsal schema upgrade and actual SQL smoke (2026-12-18 IST)

On PR #161 at 8333afe and canonical 82857c2, audited the exact migration
runner, migrations 090–095, existing admission views, contextual query
and hint promotion paths, and current rehearsal ledger. Using the
existing Neon mobster-native-migration-rehearsal branch only, confirmed
92 contiguous recorded versions, all with checksums; current checked-in
090–092 digests matched the ledger. Applied the exact additive 093–095
SQL bodies and their canonical SHA-256 ledger entries atomically in one
guarded transaction under the existing migration advisory lock namespace.
No prior ledger rows were rewritten. Independently read back 95 versions,
zero null checksums, the correct 093–095 digests, both view descriptions,
watch hint column and both GIN indexes. All 884 raw metadata rows,
624 public records / 20 domains and both existing watch jobs remained
unchanged across the transaction. No new publisher/manual indexing,
no production mutation, no full historical comparison of checksums
001–089 or execution of the native Python migration runner claimed.

Actual read-only PostgreSQL execution of SQL generated by the current
search_index and promote_discovery_hints functions: three pre-existing
exact-title positive controls retrieved their existing matching records
(3/3); independent animated short films, ocean currents, Python
tutorials in Hindi each retrieved zero candidates from this retained
rehearsal index (0/3). The pending-hint shortlist for animated short
films also had zero candidates. These were SQL-layer smoke checks,
not live publisher discovery, not gateway/ranking verification, not
new query coverage, and not a release pass. Tested the exact existing
hourly reservation SQL using a temporary named budget key in a
rehearsal savepoint: first reservation returned one row, second zero,
rolled back to the savepoint with zero residual rows. Cross-process
native WSGI/maintenance/worker integration remains unexecuted.

Buildkite current billing-period raw hosted usage calculated as
approximately 3,811 Linux AMD64 vCPU-minutes; actual remaining free
allowance still unverified. No additional potentially paid hosted
job triggered. Native PostgreSQL driver/cluster unavailable in local
executor. Hostinger cron not installed; deployed service must pass
release gates before activation. Stage 1 remains active.

### Stage 1 — isolated no-storage native verification runner (2026-12-18 IST)

The repository is public. The four pre-existing Actions workflows are
manually disabled and remain untouched. The existing Buildkite pipeline's
automatic triggers are off; its actual remaining free allowance is still
unverified. GitHub's official billing documentation confirms that standard
GitHub-hosted runners are free for public repositories:
https://docs.github.com/en/actions/concepts/billing-and-usage .
Add an isolated, branch/path-scoped standard Linux verification recipe to
the current PR only. The job checks public-repository status, uses no
secrets, cache/artifact uploads, APK, production endpoints or deployment,
and has a hard timeout; there is no recurring schedule. It runs the
existing focused native suites (including the maintenance trigger), then
the existing actual SearchGateway verifier against a fresh disposable
PostgreSQL index, with the prior failed natural query plus two independently
chosen topic queries. It uses only the existing authorized anonymous
general-web hint input and publisher validation paths, not preloaded or
manual data. Empty-result exit status remains a failed verification, not
a green release. Actual CI acceptance and results must be recorded after
the run; no native/live pass claimed here.

Actual isolated CI #1 (source a25908a):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50176182365
Standard Linux runner setup and 101/101 native regression tests passed
(3.712 s; no skips reported), including original durable demand, provider
admission, open-web, sitemap transport and maintenance-trigger suites.
The real gateway verifier then correctly exited 1 because the live result
gate was false. No preloaded rows, manual seeds, production or Hostinger
writes. In the same initially empty disposable index:

| Actual submitted query | Verified serving results | Elapsed | Public records | Public domains |
| --- | ---: | ---: | ---: | ---: |
| independent animated short films | 0 | 25.158 s | 1 | 1 |
| how do glaciers shape valleys | 0 | 2.302 s | 1 | 1 |
| jazz guitar fingerstyle lesson | 1 | 5.038 s | 2 | 1 |

Each began with zero initial matches and zero first-response results.
Three actual anonymous general-web lookups returned 9, 6 and 10 adapter
hints. The first two produced only YouTube hints after adapter filtering;
the third produced hints from five hosts and two discovery-only landings,
then automatically queued four watch jobs and verified one relevant
YouTube result. The result title matches the submitted jazz guitar intent;
no independently judged relevance beyond that title evidence. At last
query response: two raw/public records, one public domain, eight
automatically nominated origins, ten durable jobs (3 withdrawn, 3 pending,
4 retry), ten topical hints. Counts are the final measured response,
not the post-cleanup corpus. One actual indexed primary video was unrelated
to its submitted query and correctly not served. WAT sampled eight
archives successfully, found ten shape-only candidates, automatically
nominated four origins and queued six jobs; no new serving domain from
those candidates measured. This verifies that the earlier multi-WAT
sampling works live, not that coverage is broad. Further publisher checks
showed explicit transport/robots exclusions, missing primary metadata
and no usable links on one discovery-only publisher landing. No denial
bypassed. The current runner removes the local native runtime bottleneck;
the actual Stage 1 bottleneck is publisher diversity and relevant
verified video yield from independent discovery inputs, not manual
indexing, test setup or the retrieval fixture suite. Google live access
remains unverified. Stage 1 active; coverage and release false.

### Stage 1 — adaptive publisher breadth in existing general web lookup

Audit: PR #161 head 62cf2a6, canonical base, global roadmap, root rules,
replacement/release docs, public discovery adapters, shared PostgreSQL
provider reservation and durable demand/frontier, existing verification
and isolated CI #1 logs. Two of three actual queries had only one
publisher in accepted Firecrawl hints (9 and 6, all YouTube); the third
had five hosts and one serving result. Rather than a hardcoded list or
a new engine, general web lookup now measures distinct accepted public
hint URLs. When at least four distinct hints exist and >=80% originate
from one normalized hostname, the next already-permitted anonymous
lookup uses the observed hostname as a one-shot excludeDomains filter;
a query explicitly naming that publisher stays unfiltered. Every
filtered request is followed by ordinary unrestricted discovery,
including if it is empty or errors. No extra calls, retry, scraping,
account credential, manual seed, static exclusion, topic restriction,
or serving-rank change. The existing per-provider shared reservation,
privacy checks, origin leases and live source-page validation still
apply. The single transient hostname is process-local, never attached
to an account or persisted as a new exclusion list; dispatcher restart
may lose this optimization, not a durable crawl job. The unfiltered
lookup remains the fallback and indexed videos remain eligible.
Official API domain filters:
https://github.com/firecrawl/firecrawl-docs/blob/main/api-reference/endpoint/search.mdx
Add fixture regressions for the one-shot transition, distinct hints,
explicit publisher query, failure and unchanged call count. Re-run the
same actual cold-index workload with the isolated free standard runner;
release remains false until observed results establish broader coverage.

Actual isolated CI #2 (24d3315):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50179012238
103/103 native regressions passed (3.552 s, no skips reported). First
query's nine accepted hints were entirely YouTube; the adaptive route
observed the dominant hostname. On the next authorized lookup for
"how do glaciers shape valleys", it actually sent the temporary
youtube.com exclusion. The remote request timed out after 7.148 s;
no second call was attempted and ordinary unrestricted lookup resumed
for the third query. Third lookup returned ten accepted hints from five
hosts, two discovery-only landings, four watch jobs, and one relevant
independently verified YouTube result. The actual filter activation is
verified, but successful filtered retrieval and broad result coverage
are not. Existing shared provider cooldown/failure accounting applied.
Exactly three provider calls for three queries; no new provider or
authenticated/paid request.

| Query | Verified results | Elapsed | First-response results |
| --- | ---: | ---: | ---: |
| independent animated short films | 0 | 26.858 s | 0 |
| how do glaciers shape valleys | 0 | 25.126 s | 0 |
| jazz guitar fingerstyle lesson | 1 | 2.614 s | 1 |

All began without initial matching records. Last measured response had
2 raw/public records, 1 public domain, 8 automatically nominated origins,
10 durable jobs (2 withdrawn, 6 pending, 2 retry), 10 topical hints.
WAT again sampled 8/8 files successfully (10 shape-only hints, 4
automatically nominated origins, 6 jobs). One observed response was
faster than CI #1 (5.038 s to 2.614 s), but the live runs vary; there is
no statistical performance or coverage improvement claim. The verifier
correctly failed with exit 1 (1/3 nonempty, only YouTube serving,
release false). This is a genuine failed live diversity attempt, not
a milestone pass. Next: improve resilience and independent publisher
yield within the existing authorized discovery/frontier; Google live
access remains unverified. No new manual data, production changes,
merge, APK or paid capacity. Stage 1 active; zero fully completed stages.

### Stage 1 — second authorized independent full-web hint input

Audit of PR #161 at af9f500, canonical 82857c2, AGENTS, binding
roadmap, replacement/release docs, existing discovery adapter and
provider-budget implementation, admission, watch jobs and original
publisher crawler, and actual CI #2 logs: the anonymous Firecrawl
lookup returned exclusively YouTube for the first query; its actual
diversity request timed out. Improving ranking cannot create missing
publisher metadata. Add the openly documented, keyless FreeSerp Global
full-web API as an optional query discovery hint input, behind the
existing MOBSTER_FREE_URL_DISCOVERY grant. This is not a new serving
engine nor a curated publisher list. Official docs explicitly invite
programmatic access, no account/key/billing, reasonable traffic and
identification: https://freeserp.ai/docs.php and https://freeserp.ai/ .
Identify MobsterVideoBot, reserve at most one request per five seconds
globally through the existing PostgreSQL provider budget, retain
existing private-query checks, fixed endpoint, no redirects, bounded
JSON and timeout. Reject silent fallback to the homepage profiles
index, oversize/malformed replies, unsafe URLs; only use public result
URL/title as a nomination. Original publisher evidence, access/robots
rules, durable queue, dedup, index and unchanged relevance required
before serving. No raw result text retained. Purili was investigated
but excluded because its https://puri.li/terms restrict use to personal
non-commercial purposes; not suitable for this product. FreeSerp
coverage/billing representations are from the operator's public docs,
not an SLA or independently measured corpus. Google authorization
remains unresolved.

Extend the existing isolated native verifier to select independently
authorized keyless sources, with the existing Firecrawl default unchanged.
Explicitly test FreeSerp alone from an empty disposable PostgreSQL index
with the same three submitted queries. No extra routine build trigger,
paid service, manual publisher, seeded video, production writes or
deployment. The CI workload remains gate-failing if actual coverage is
missing; no pass claimed until logs are observed.

Actual isolated CI #3 (eaf58b9):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50182437309
104/104 native tests passed (4.914 s). All three actual new independent
index calls succeeded in 1.723, 1.095 and 0.565 s respectively; 12, 10
and 12 accepted discovery hints from 11, 10 and 9 distinct hosts (30
unique hint domains overall). All three searches began with zero local
matches. At first query response 12 nominated origins/14 jobs; second
20/22; third 28/31, including automatic WAT nominations. Final 31 topical
hints, 20 retry, 10 withdrawn, 1 pending. WAT 8/8 sampled; 10 shape hints.
No raw/public video records, no serving domain, 0/3 nonempty results.
Query elapsed 25.982, 25.264, 26.778 s. The official API is now live
verified as a broad independent discovery input; these are discovery
coverage measurements, not relevant-video serving improvement. Actual
sources included festival, educational, music and other publishers;
several had no primary video evidence, 403/robots/transport denials,
or real links but no independently verified child. No bypass. CI exit 1
correctly keeps Stage 1 incomplete.

### Stage 1 — metadata-only child links from live publisher documents

Audit of CI #3 (eaf58b9), existing watch/link expansion, registered
oEmbed verification, shared budget, demand lease and source grant:
independent search found educational publisher www.rgs.org with an
observed watch link, but expand_demand_links only accepted HTML crawler
targets, so integration-policy HTML-excluded destinations were never
passed to the already implemented authorized JSON metadata lane.
Independent public evidence of the relevant link pattern:
https://www.rgs.org/schools/resources-for-schools/glaciation-and-geological-timescales/how-glaciers-shape-the-land-and-what-they-leave-behind
contains public YouTube video watch links while remaining an educational
document, not itself a video. Do not index that document or manually add
its URL. Canonicalize only already supported public single-video URL
formats on publisher anchor discovery. Extract the existing direct
publisher-JSON verifier into a shared helper and route eligible one-hop
linked watch URLs to the official registered same-origin JSON endpoint,
not HTML scraping. Existing cross-instance per-host reservation, active
demand generation, current explicit publisher grant, robots, independent
public evidence and serving relevance still apply. No raw query is
reconstructed or attached to the linked request. Ordinary independent
HTML child validation and strict-mode behavior stay unchanged. Fixtures
exercise an actual durable demand, nofollow exclusion, canonical link,
same-origin endpoint, new public child and no parent/search-hint admission.
Re-run the same existing isolated live workload to see if source-derived
link expansion actually returns more relevant videos.


Actual isolated CI #4 (856f0e4):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50183565495
105/105 native tests passed in 4.381 s, including the new linked
metadata-only demand regression. Three real independent index requests
succeeded (949/925/237 ms; 12/10/12 accepted hints, same 30 distinct hint
domains as #3). Real RGS watch-link observation proceeded through the
existing official publisher JSON route: log reports indexed=1 linked=True,
then verified_endpoint_children=1. Empty index grew to one verified public
record on one domain, versus zero on #3. No document admission, manual
seed or publisher-specific URL edit. This validates the repaired path
in live traffic, but not broad result retrieval: no tested query returned
a ranked video. The admitted child's title/relevance was not emitted
by the verifier, so do not infer why it did not match the query or claim
ranking is defective without further evidence. Last measured response
had 24 nominated origins, 25 durable watch jobs, 25 topical hints
(7 withdrawn, 16 retry, 2 pending), 1 raw/public record, 1 indexed domain,
0 served domains; WAT completion not reported in this run.
Query elapsed 25.146/25.085/26.413 s; all first responses empty. Live
gate correctly exit 1 (0/3 nonempty). Link-endpoint verification uses
the same existing synchronous JSON lane and active-demand fence; it
does not separately persist a durable child job. Next priority is actual
video-specific candidate yield and measured relevance from combined
authorized discovery inputs, including public declared video links,
without treating article pages or unverified hints as results. A
combined workload including previously proven catalogue inputs must
measure independent-web contribution separately; do not replace the
independent-coverage gate with catalogue-only success. No production,
merge, paid activation or APK. Stage 1 still active; 0 of 8 fully passed.


### Stage 1 — declared embedded video identity and combined cold-start verification

Audit of AGENTS, binding roadmap, replacement and release docs, canonical
82857c2, PR #161 at f95e8b7, latest CI #4 and the existing watch parser,
canonical URL helper, one-hop expansion, public publisher JSON verification,
persistent frontier and shared ranking: the last live workload observed
VideoObject declarations on several non-primary publisher documents without
outbound watch links. Existing expansion considered declared watch URLs but
discarded an explicit player declaration even when it encoded an exact known
public watch identity. Add narrow optional identity normalization for
single-video embedded URLs (YouTube and Vimeo formats). For public metadata
landing/uncertainty only, collect bounded explicitly declared iframe or
VideoObject embed identities as discovery hints and route the resulting
watch URL through the same original-publisher validation. Do not fetch
player URLs or arbitrary iframe origins, retain access tokens, accept
private hashes or playlists, relax parent opt-out/access checks, index a
document or infer playback rights. The generic arbitrary-publisher declared
watch-link and existing crawl mechanisms remain authoritative; neither
identity adapter defines the full engine's publisher coverage. Generic
declared watch URLs reuse the existing canonical watch normalization.
Regression fixtures cover valid mapping, negative cases, nofollow,
noindex, restricted parent, actual demand and independently verified child
indexing with no player HTML request.

Extend existing disposable live verifier to test the same three submitted
queries in separate empty databases with web-only FreeSerp and combined
FreeSerp + Sepia + Archive. The two isolated jobs run concurrently with
existing bounded provider budgets (at most two overlapping FreeSerp
requests, no provider quota bypass). Combined mode observes independent
publisher work even when a quicker input returns an initial result.
Log bounded newly verified public record titles, watch URLs and actual
persisted evidence categories so that nonempty serving and indexed-but-
unserved records are distinguishable. Categories are not causal source
attribution in combined mode; the isolated independent-only result is
reported separately and cannot be replaced by catalogue-only success.
No new source registry, manual seeds, production changes, merge, paid
service or APK. Actual live gate and stage completion remain unverified
until logs are examined.


Actual isolated CI #5 (4d966c9):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50215252372
Both native suites passed 107/107 (web-only 4.028 s, combined 4.898 s).
Web-only made 3/3 successful FreeSerp requests and at last response
reported 29 automatically nominated origins, 37 durable jobs (8 withdrawn,
22 retry, 7 pending), 1 verified record on 1 domain. Real Glasgow film
festival source led to an independently verified YouTube video titled
"GFF24 Industry: Animatic Live Pitch"; this public record did not match
the submitted query and was not served. Combined made 8 actual requests
(Archive and Sepia three each; FreeSerp one success, one ValueError and
one suppressed by existing backoff). It discovered 13 origins, 20 jobs
and 1 public record from an actual design publisher's linked video,
"Dear Basketball Trailer - Oscar Shorts 2018", not served for the
query. Thus the new link path works but both live workflows failed
0/3 nonempty, 0 served domains. No claim of relevance improvement.
The logs expose two separate acquisition defects: Archive returned zero
candidates on all three title-AND catalogue searches; Sepia returned
4/7/5 candidates but none passed the original query's rank. The original
90-second per-host metadata reservation may also postpone a later linked
verification without leaving a durable child job; no quota relaxation
or bypass is justified. Need preserve deferred child work within the
existing frontier, and keep independent-only coverage gate separate.

### Stage 1 — bounded catalogue recall without weakening serving relevance

Audit of current PR #161 4d966c9, canonical 82857c2, AGENTS, search roadmap,
replacement/release docs, native tests, CI #5, existing Archive query
builder, discovery adapter, ranking, and original publisher metadata
admission: exact title conjunction for every term resulted in 0/3
candidate sets on the actual long queries. Reuse the same Archive
advanced-search API once per demand lookup and its documented fielded
Boolean query grammar
(https://archivesupport.zendesk.com/hc/en-us/articles/360043648052-Search-Building-powerful-complex-queries).
Only the optional supplemental demand adapter uses a bounded title
combination recall expression (at least 60% of up to six literal terms,
minimum two) for unnumbered requests of three or more distinct words.
No extra request, cost, change to external provider UI/ranking, new
catalogue engine, manual URL, or relaxation of original full-query rank,
independent publisher verification, metadata type/access checks or
exact numbered/season behavior. Existing interactive Archive lookup
keeps strict title-conjunctive retrieval and sort; the discovery-only
broad query uses the endpoint's default search order. Re-run the same
combined test from an empty index, with the independent-only CI #5
result separately retained and unpassed. Combined results cannot
establish independent-open-web coverage. No production or paid changes.


Actual isolated CI #6 (f912492):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50216145010
108/108 native tests passed (5.366 s). All nine live input requests
succeeded; Archive returned 9, 7, 1 ranked hints (17 total versus zero
in #5). First query still had no independently admitted Archive result.
Second admitted two actual videos unrelated to glaciers ("How do
resident opinions shape community programs?" and "Carrie Mae Weems:
How do you shape an idea?"). Third admitted a jazz guitar lesson
whose title lacks the requested fingerstyle qualifier. None was returned
by serving retrieval. A real linked trailer was also indexed but unserved.
Final 30 origins, 57 durable jobs (12 withdrawn, 27 pending, 18 retry),
4 verified public records on 2 domains, 0/3 nonempty, 0 served domains;
elapsed 25.331/25.175/25.180 seconds. These were separately independently
verified public videos, but acquisition relevance failed: interrogative
framing words were counted as substantive matches. Do not claim result
coverage improved.

### Shared-contract defect — question framing and verified context

Audit of native #6 logs, existing query rank, SQL index candidate
retrieval, demand scheduling and Archive item verifier confirms a
cross-stage shared defect: question framing ("how do") contributed two
of the three matching words to irrelevant catalogue recall. Fix before
more acquisition by a conservative shared topic projection for
recognized leading English question frames only with at least three
remaining content terms and no digits. Retain original query and
exact original title priority; no changes to numbered, short and
non-question queries, privacy gate, or interactive provider lookup.
Use the same projection in demand recall/hint promotion, canonical
SQL submitted search and the canonical ranker/context matching.
Preserve all actual topic terms for serving candidate retrieval.
Archive context must come from the independently fetched publisher
movie metadata, bounded using the existing description contract,
not external search snippet. Use that verified context in the existing
ranker before persistence. Native tests demonstrate rejecting the
actual false-positive pattern, retrieval/ranking agreement including
exact-question title ordering and context, preserving numbers and
short titles, and bounded independently verified description.
This is a confirmed shared-contract defect, not permission to begin
unrelated Stage 5 work or lower the Stage 1 release gate.


Actual isolated CI #7 (9cd565f):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50216893712
110/110 native regressions passed (5.775 s). All nine actual lookup
requests succeeded. Archive returned 9/0/1 ranked hints, eliminating
the previous glacier-query seven framing-word matches and both unrelated
public video admissions. FreeSerp returned 12/10/12 hints; the corrected
glacier topic rank recognized 2 relevant hints rather than 1 previously.
Sepia returned 4/7/5 hints, none ranked relevant. First query independently
indexed the linked "Dear Basketball Trailer - Oscar Shorts 2018" and
third indexed "MDBG Delta Blues Guitar Lesson: Jazz, Django Reinhardt:
TEARS"; neither matched the strict serving retrieval. Second query
indexed no record and did not admit either previously observed unrelated
video. Final 29 automatically nominated origins, 37 durable watch jobs
(4 pending, 11 withdrawn, 22 retry), 37 topical hints, 2 independently
verified public records across 2 domains, zero served domains. Actual
query elapsed 25.329/26.997/25.146 s, all initially empty and all final
results empty; exit 1. Question defect is native- and live-verified for
the observed false-positive admission, but serving coverage is not
improved. Records and counts are isolated-run measurements, not
production corpus growth. No Google credential or live Google access,
manual index, new paid service, merge, APK or production change.
Stop treating hint-count gains as stage completion. Remaining high-
priority concrete blocker: metadata-only child candidates are dropped
when the existing shared publisher reservation is held (e.g. the earlier
verified YouTube document link consumed the budget before RGS was
observed). Preserve these as independently revalidated durable jobs
in the existing frontier instead of bypassing quota or creating a
parallel crawler. Independent video-specific search inputs and actual
broad-query relevance remain unpassed; 0/8 stages fully verified.

### Stage 1 — preserve deferred publisher metadata jobs

Audited canonical 82857c2 and PR #161 cf549c37, root AGENTS, roadmap,
replacement/release contracts, shared PostgreSQL frontier, demand dispatch,
maintenance worker, existing metadata registry and source policy, sitemap
leases, ranking/serving projection and prior actual CI #7. The synchronous
metadata-only endpoint verification path discarded direct or discovered
child URLs whenever the shared publisher reservation was unavailable.
It also did not leave a durable refresh job. Move these candidate URLs
into the existing watch-source, watch-job and validation tables. A worker
must still independently resolve a current official same-origin JSON
endpoint and enforce existing publisher/robots/privacy/access policy.
Metadata-only origins are excluded from sitemap and strict HTML scheduling;
the general open-web HTML crawler is unchanged. No new provider list,
credential, migration, parallel crawler, manual index or relaxed rate
limit. Preserve eligible pending/retry jobs (and demand associations) while
the existing 90-second publisher budget is held; dedupe, enforce disabled
sources, guard leases, atomically persist bounded child expansion, retry
with existing backoff, and revalidate or withdraw via the existing public
projection. No raw search terms are added to publisher metadata requests.

Implementation 9ed5f3a, portable SQL correction 098c5f9. CI #8
(50218759220) failed native tests because the runtime did not support
ends_with(text,unknown); replaced with a portable suffix predicate and
reran the same suite. CI #9 (50218931738) native regression step passed
(111/111 tests in 4.888 seconds). Includes mocked
publisher responses in a real disposable database: shared cooldown,
late demand coalescing, demand expiry/restart, verification, strict/sitemap
exclusion, withdrawal, disabled source and atomic link expansion.
Added a bounded post-query observation window
with read-only gateway checks, no seed records, clock changes or forced
worker wakes; retain the immediate cold-query gate independently. No
Google live access, production change, merge, APK or paid service.

Actual CI #9 (098c5f9):
https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50218931738
111/111 native tests passed in 4.888 s. All nine external lookups succeeded.
At the final cold-query snapshot: 31 automatically identified origins,
59 persistent watch jobs (24 pending, 21 retry, 12 withdrawn, 2 review),
43 topic hints, 3 stored documents and 2 public-view records across 2
domains; 12 metadata-only jobs (1 verified, 11 pending with zero failures
and a 12-second shared host wait). Earlier snapshots had 4 then 6 such
jobs retained, not discarded. The actual scheduled worker subsequently
verified a second metadata-only video without a new query, forced wake,
manual clock advance or lowered publisher cooldown. At the separate
post-query snapshot, 2 metadata jobs were verified and 10 pending, all
zero failures, respecting the next 89-second shared host wait. The late
total public corpus was not separately measured. This establishes the
specific durable deferral and retry path with real publisher responses.
All three actual query responses remained empty (25.363/26.865/25.167 s),
and all three read-only late gateway queries also remained empty. Run
exit 1; release gate false. Further work must focus on actual relevant
independent video acquisition and current-demand prioritization, not
incrementing the queue size or compromising publisher rules. No Stage 1
completion, production or paid changes, Google live access, merge or APK.

### December 18–20, 2026 — demand discovery, ranking and API recovery

Audited the owner rules, replacement and release contracts, canonical
82857c2 and 78aeb62, PR #161, mobile request and retry paths, gateway,
ranker, provider reservations, validation leases, public projection,
semantic worker, migration code and recent CI logs. The revision on the
live services is separate from this development branch. The measurements
below use the existing search route against an initially empty disposable
PostgreSQL database. No queries are built into product behavior. Only the
verification recipe submits evaluation queries.

- [Run 10](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50220738564)
  streamed lookups in completion order, ran three concurrent watch slots
  and retained the per-origin lease. 113 focused checks passed. One of
  three web-only queries returned a video. Three full backend tests failed.
- [Run 11](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50254948201)
  corrected the catalogue tests and prioritized active demand. A single
  temporary diversity filter can apply to a repeated phrase that was
  dominated by one host. Unrelated queries start unrestricted. 115 focused
  tests and 1,006 backend, 153 crawler and 252 Rust tests passed. Web-only
  still returned one of three, jazz at 19.121 seconds.
- [Run 12](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50255859196)
  added earliest-due wakes, adaptive revisits and automatic optional local
  embeddings on verified public rows. Observed 11 of 11 vectors, 0/7 first
  responses, 5/7 after polling and 3/7 later lexical hits. A wrong Urdu
  cricket match demonstrated why nonempty does not measure relevance.
- [Run 13](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50256871214)
  kept Android polling during active validation and routed eligible
  sitemap and archive hints to existing workers. 1,424 regressions passed.
  [Run 14](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50258068728)
  covered cross-script concept matching and avoided redundant catalogue
  revisits. 1,426 regressions passed. A three-case diagnostic exposed PHP
  on a Python query. The follow-up required subject evidence, recognized
  exact paired hashtags via indexed title terms and left episode checks
  strict. [Run 15](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50259287152)
  stopped on a concurrent lock failure before real queries.
- [Run 16](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50259728409)
  coalesced lookups by keyed demand digest without waiting on an active
  row. Verification and provider requests shared five network threads.
  141 focused tests passed. The live run had 0/7 first hits and 5/7 after
  polling. An intermittent database pool session test failed separately.
- [Run 17](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50303896677)
  reserved a pool slot to test reuse of the same session deterministically.
  Five repeats passed separately from 1,020 backend, 153 crawler, 252 Rust
  and five Android JVM tests. One leading nomination per demand and
  publisher now has priority within the existing metadata cooldown.

Run 17 used the seven original combined cases in the verification recipe.
The 28 lookup attempts included two general web inputs and two catalogue
inputs. No initial response returned a video (1.413–3.026 seconds).
Five queries returned videos after polling (first hit 5.025–9.051 seconds).
Title review found clear top matches for the Hindi interview, cricket and
ABBA queries. Animation did not establish independence and the initial
jazz lesson did not establish fingerstyle. Both Python in Hindi and the
glacier question were empty. The scheduled worker grew the committed
public set from 14 at the cold checkpoint to 17 across four domains, with
17 current embeddings. After workers closed, lexical retrieval returned
4/7 and combined retrieval 6/7, including a fingerstyle lesson and a Hindi
Python tutorial. A video about glacier movement did not establish valley
formation. Across all 19 probes including negative controls, lexical
returned 8 and combined 13. These are hit counts, not relevance grades.

Separately, a read-only rehearsal snapshot held 624 public records across
20 domains. Of these 461 had positive durations and none had descriptions.
Bound queries from the actual public search SQL hit 3/3 title controls but
0/26 original, 0/8 mixed-language and 0/7 current probes. This fixed
snapshot did not run demand discovery. Do not combine it with historical
Termux exports or treat disposable CI growth as production coverage.

The configured Android All and Videos tabs now submit through the same
progressive gateway as Web videos, with direct links handled first. This
preserves local search, avoids a second global request and does not send
typing prefixes or account history to discovery. Account changes cancel
stale results. Existing blocks and source-page-only restrictions remain.
[Run 18](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50304392897)
passed 1,433 regressions including eight JVM tests. Runs 18–22 exposed
Android SDK, build Python and missing compile-time resource issues.
[Run 23](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50548422503)
passed all 1,433 and compiled Android with Gradle 9.9.3, JDK 21, Python
3.11 and platform 37.0. The runner used an ephemeral blank client ID
resource with Google Services skipped. No APK, device or sign-in test.

On December 18 the owner approved recovery through 089 only. Verified
a compute-free recovery checkpoint at the pre-change position, ran all
29 missing deployed migrations under lock and verified checksums and
an empty repeat plan. The live API then reported ready with all four
dependencies true. On December 20 both services reported 78aeb62 live.
Production was at 089 and rehearsal at 095. No search migration,
canonical merge or search deployment was performed. The release guide
records the remaining recovery, authorization and smoke requirements.

### December 20 — independent web acquisition, run 24

[Run 24](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50548730398)
at c1ec75d used a transient snippet-overlap count to order weak hints.
It never stores snippets or uses them as publisher evidence. Only
deferred metadata jobs split publisher priority. Ordinary HTML jobs
retain one-hop expansion. Verified 1,021 backend, 153 crawler, 252 Rust
and eight Android JVM tests. The 143 focused checks and five repeated
pool resets are separate overlapping checks.

On the same three web-only queries as runs 10 and 11, there were six
lookups including one FreeSerp ValueError. No first response returned
a hit (3.026–3.033 s). One query returned a video inside the polling
window at 5.049 s. Delayed lexical reads returned 2/3. After worker
shutdown the optional combined reader returned 3/3 on three public
videos with three embeddings, all from one publisher. Both the jazz
fingerstyle lesson and the glacier valley formation video matched their
topics. The animated short did not establish independence. The typo
probe also retrieved the jazz lesson. The two subsequent cold queries
still had five and eleven seconds of publisher cooldown left at the
end of polling. The gateway did not serve any pending hint. The live
gate exited 1. These delayed matches do not establish first-response
quality, independent publisher breadth or production coverage.

### December 20 — production diagnosis and delayed search results

Audited the deployed 78aeb62 WSGI gateway, Render key names, production
ledger, source and watch-job counts, Android HTTPS origin, 090–095 SQL
and the application code on PR #161. The deployed general-audience view
had zero visible documents, no enabled watch publishers and no queued
watch jobs. The production database did contain recent primary documents.
To distinguish visibility from retrieval, executed only SELECTs against
the snapshot. Inlined the visibility predicate from 091 and the nullable
description from 093 into the current search_index query. The three
existing title controls returned candidates. None of the 26 original,
eight mixed or seven current queries returned any candidates. This was
a read-only projection with no new migration, search request, index
import, permission change or crawl. Broader visibility alone would not
answer the tested queries.

The Android polling window used to end while relevant jobs still waited
for an origin. Commit 54f54ee added page-zero refresh using the existing
gateway with a read-only index transaction, normal auth and rate limits.
A coarse wait allows a single extra foreground read after the normal
window for empty results. No new submission or activity on suggestions,
pagination, changed accounts, changed tabs or abandoned screens.
The verifier scores duplicate identities, non-video rows, invalid links
and episode mismatches with the existing evaluator. No automatic positive
relevance labels are assigned. A late result never converts an empty
cold case to a pass.

[Run 25](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50549687783)
passed 1,437 regressions and 145 overlapping focused checks. Web-only
had 0/3 first hits, 1/3 inside the window and 0/2 on the new delayed
reads. Both delays were ten seconds. Log timestamps showed a worker
oversleeping the end of a reservation and a shorter HTML delay masking
the metadata delay. The Android job could not resolve a Compose plugin.
[Run 26](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50550007726)
compiled the updated client in 3m13s without changing the dependency
version. Its new test callback failed to accept WSGI exc_info. Fixed
the test callback and reran the real application entry point.

[Run 27](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50550302255)
at 448508c kept the worker's wake time for a leading public metadata
job even after demand expired. The worker still respects the full lease,
publisher wait and disable flags. Existing per-host cooldowns and the
three-query workload were unchanged. One pending registered metadata
job takes precedence over a short HTML cooldown for the final read.

| Independent query | First response | First nonempty observation | Title assessment |
| --- | ---: | ---: | --- |
| independent animated short films | empty, 732 ms | 4.790 s | Animated short, independence unclear |
| how do glaciers shape valleys | empty, 1.078 s | 35.275 s, delayed read | Glacier carving of U-shaped valleys |
| jazz guitar fingerstyle lesson | empty, 722 ms | 41.939 s, delayed read | Fingerstyle jazz guitar lesson |

Six web lookups. Both delayed reads returned a verified video. Only 1/3
inside the original polling window. Four public documents from one host,
four current embeddings. Lexical 2/3 and optional combined 3/3 after the
worker closed. The misspelled fingerstyle probe hit in both modes. No
structural faults. Web-only exit 1, release false. The title assessment
does not prove playback or broad relevance.

The same run passed 1,024 backend, 153 crawler, 252 Rust and nine JVM
tests. Another 146 focused tests and five pool resets overlap those
suites. The disposable versioned WSGI application handled 14 requests
on the empty database and 18 separately on the post-discovery database.
Both used two fresh test passkey accounts, the normal authentication and
rate-limit middleware, history isolation and revocation after logout.
On the latter run two of three lexical queries had a nonempty personalized
page. No new discovery worker or implicit history write occurred during
refresh. These were in-process API checks without production credentials,
a real mobile authenticator, live HTTPS or APK packaging.

### December 20 — quick topic changes under the shared lookup budget

Audited PR #161 448508c, the canonical search request flow, the provider
reservation table, cancellation, public-phrase checks, the new refresh
protocol, the live probe and runs 25–27. A second distinct submitted
phrase previously got no lookup when every input was still in its short
global cooldown. The client could keep reading an empty index. Commit
9eceb2d allows one background wait of up to five seconds plus scheduling
margin when no input can start and a normal reservation is nearly due.
It releases the database connection first. Cancellation, replacement,
expiry or a lost reservation prevents dispatch. No retries of failed
lookups or bypass of provider backoff. The application still owns all
budgets. The HTTPS probe now uses read-only polling where supported,
reports first and delayed observations separately, and retains its
original attempt and time limits.

[Run 28](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50550849486)
passed 1,026 backend, 155 crawler, 252 Rust and nine JVM tests. Five
additional pool resets and the 14-request empty-database WSGI check
passed separately. Checked all applied migrations against the runner's
accepted checksum set, including the previously accepted legacy digest.
All 89 in production and all 95 in rehearsal matched in order. No
production mutation was needed for this check.

The separate combined diagnostic submitted "python tutorials" once
and switched immediately to "ocean currents" at 3.030 seconds. Four
first-request lookups started at 36–40 ms. Three second-request lookups
started at 5.044–5.045 s under the shared reservations. No additional
Firecrawl request was made during its cooldown. Both initial pages
were empty. The active second query got a first verified result 7.046 s
after submission. The original window ended with two Archive videos,
"Ocean Currents" and "Ocean Currents Benjamin Franklin & The Gulf Stream".
Both were returned on the later 6 ms lexical and 9 ms combined reads.
Five public videos from two domains were committed across the two
submissions. Five current local embeddings were observed. The WSGI
guest and personalized reads were nonempty for the second query and
the account checks passed. The abandoned first search was not scored
as a success. 148 focused tests overlap the full backend suite.

Run 28 passed the narrow topic-change diagnostic. Its output explicitly
retains release_passed=false. The failing cold and independent diversity
gate from run 27 remains open. There is no new production search rollout,
Google access, paid infrastructure or APK.

### December 20 — use the remaining first-response window for publisher verification

Audited the owner rules, release and replacement notes, canonical 11ffd12,
PR #161 at 933375c, runs 27 and 28, the Android submission and refresh
paths, WSGI, discovery workers, watch leases, public projection and ranker.
In run 27 the first lookup finished at about 0.7 s. Its publisher committed
at about 2.7 s. The first page had already returned empty. The gateway
now spends only the unused portion of the same three-second wait on an
outstanding watch job. An in-process completion can wake it early. Each
reread uses PostgreSQL in a read-only transaction, with at most three
rereads and no connection held while waiting. No new external requests,
scheduling changes, serving evidence or longer publisher budget.

Local checks on disposable PostgreSQL 16.2 with pg_trgm, using authenticated
loopback because filesystem sockets were unavailable, passed 155 focused
tests. The synchronized commit regression passed six more times. The
initial local unseeded check failed 0/3 with publisher DNS failures and
a denied web input. The 18-request account and history checks passed
against that empty database. Rust passed 18 directory and 234 node tests.
The owner authorized the existing free isolated workflow for live tests.
This local evidence leaves independent acquisition and release open.

### December 20 — select direct watch candidates beyond the initial page

Rechecked PR #161 at bda03b8 against canonical 11ffd12, the public
URL rules, registry, admission frontier and search contracts. Run 27
and a local unseeded metadata-only diagnostic showed that directories
could exhaust the first twelve hints. In the 40-row animation response,
two direct watch paths first appeared at ranks 17 and 20. Two of four
diagnostic calls fell back to site profiles, which remain excluded.

The [web API](https://freeserp.ai/docs.php) allows a larger bounded page.
Use one request, at most 40 raw rows under the same byte limit, at most
12 deduplicated hints, and up to three direct publishers with half or
more of the submitted topic in their titles. Preserve other leads in
source order. A direct link breaks ties between weak crawl hints only.
No serving threshold, credential, interval or job budget changes.
The seven focused modules passed 157 tests on disposable PostgreSQL.
Live publisher diversity must still be measured independently.

### December 20 — verify publisher-declared video endpoints

[Run 29](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50576835968)
at bda03b8 passed 155 focused checks and the three regression jobs.
The independent gate failed. The first publisher committed at 2.9 s.
Its animation appeared on a combined read at 4.925 s and still did
not establish independence. Neither glacier nor jazz returned in the
original window. Delayed reads hit at 36.881 and 40.169 s. All three
public videos used one publisher. Both attempted FreeSerp lookups failed.
Five web lookups, 0/3 first responses, 1/3 within the window, 3/3
embeddings, 18 WSGI requests, two nonempty personalized lexical pages.
A longer wait for hints alone cannot fix this source concentration.

Audited canonical 11ffd12 and PR #161 at 51c7a96, including the release
conditions, publisher observer, registry, job locks, metadata projection,
search gateway, tests and Android refresh flow. The public HTML fallback
previously required a matching registry entry. Recognize a single
[JSON oEmbed discovery link](https://oembed.com/#section4) in a self-canonical
page head. Require exact watch identity and same-origin endpoint. Rebuild
the query, enforce robots and all existing publisher response checks,
ignore supplied HTML and never issue a second verification request on
failure. This grants no review or playback rights. Inconclusive pages
log only structural counts and flags alongside the existing host.

189 focused local tests passed. The separate web-only breadth run uses
the same seven submissions as combined mode without catalogue inputs.
The original three-query control, observation windows, source cooldowns
and failure criteria are retained. No production changes.

### December 20 — crawler merge and fair topic promotion

[PR 165](https://github.com/inzyhere/UniversalVideoExtractor/pull/165)
merged the standalone crawler and notes as 0b11dea. The canonical tree
matched the isolated checkout byte for byte. Two regressions reproduced
inert HTML influencing video evidence. Both now pass with the full
236 node and 18 directory tests on both branches. Synced the canonical
tree into #161 at 0251efb. No search service deployment.

Reviewed the demand lookup, GIN hint index in 095, leases, source grants,
the watch worker and the existing snapshot backfill against that base,
the architecture and release notes, and the run 29 evidence. A single
publisher with 2,000 eligible old URLs took 24/24 slots before an equally
relevant new publisher could participate. The global 128-row cap now
follows per-origin ordering. The same disposable PostgreSQL test now
selects 23 plus 1, retains all 2,004 jobs, skips a disabled origin, a
future job and an unrelated title, and serves zero unverified hints.
The 750 ms statement timeout and 24-job budget remain. Passed 190
focused tests. This covers queue fairness when matches exist. The cold
acquisition and sustained multi-worker gates require separate evidence.

### December 20 — publisher opt-outs and competing queue consumers

Audited canonical 0b11dea and repair 1f56d70 against the release and
architecture notes. The immediate catalogue path checked revocation at
write time, while the existing renewal path also checked before I/O.
A disabled Archive origin and a disabled PeerTube instance each still
reached a verifier in the new failure test. Both now stop before the
publisher request. The database connection closes before network work.
Keep the separate watch grant for HTML and the existing persistence checks.

Two dispatcher instances with three slots each shared one disposable
PostgreSQL database. The first six jobs synchronized in the observer.
Across ten runs of 72 jobs and 12 origins, each URL was observed once
per run, with no concurrent observation on the same origin. All 72
committed per run and none acquired a general-audience review. Ten runs
took 5.316 seconds here including setup. These are local zero-delay
observations with background scans stubbed. They measure contention,
not external fetch latency or production capacity. All 192 focused
tests passed. No provider calls, schema edits or rollout in this change.

### December 20 — web-only breadth and language mismatch

[Run 30](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50577436919)
at 365f330 started empty. No catalogue input. All three regression
jobs passed. 189 focused tests, 14 provider calls, 0/7 first responses,
3/7 within the original window across YouTube, Dailymotion and Febspot.
All four separate delayed reads succeeded. The cold gate failed.

| Submission | First observed nonempty result | Evidence |
| --- | ---: | --- |
| Independent animated short films | 4.918 s | Animated short. Independence unconfirmed. |
| How do glaciers shape valleys | 35.163 s | Delayed. Glacial erosion and U-shaped valleys. |
| Jazz guitar fingerstyle lesson | 40.180 s | Delayed. Fingerstyle exercise. |
| शाहरुख खान इंटरव्यू | 15.080 s | Interview on Dailymotion. |
| Python tutorial in Hindi | 65.165 s | Delayed. Title names topic and language. |
| Cricket highlights | 9.051 s | Local cricket news. Match footage unconfirmed. |
| ABBA The Winner Takes It All | 100.152 s | Delayed. Artist and song in title. |

After closing workers the public view contained 19 records and 19 current
embeddings. Lexical reads returned 5/7. Combined reads returned 7/7 in
10–13 ms on that tiny corpus. The authenticated WSGI smoke used 26 requests,
two disposable accounts, 5 nonempty personalized lexical queries, isolated
history and revoked-session rejection. No automatic relevance verdict.

The extra Hindi jazz lesson probe surfaced a Python tutorial in combined
mode and nothing in lexical mode. Audited 0b11dea and ee310ae, the query
and language contracts, hint GIN, serving predicates and semantic filtering.
The frontier used literal words even for reviewed aliases. Share bound
concept predicates with the existing index, preserving each required term.
Extend the existing music and instruction vocabulary across scripts.
Five failing checks reproduced the wrong topic and missed promotion.
They now pass, including Hindi, Urdu, mixed-script, wrong instrument,
numbered intent, no unverified serving and no refresh dispatch. All 1,036
backend tests passed using disposable PostgreSQL. No query-specific URL,
external rewrite, new index or change to the similarity threshold.

### December 20 — native HTML evidence on demand

Compared canonical 0b11dea to repair 86110cf, including the original
robots and watch-page policy, release gates, Rust admission, PostgreSQL
projection and the run 30 logs. The demand parser missed native sources
where the publisher supplied no Open Graph player. A hidden template
could also nominate children. Both failures reproduced locally.

For the public metadata path only, require one native video with a
recognized source, a self-canonical page and a single explicit video
type, title and safe thumbnail. No media fetch, stream URL storage,
access grant or inference from a generic embed. Ignore inert templates
and raw text. Preserve contradictory declarations and opt-outs as
exclusions. The eleven focused modules passed 217 tests on disposable
PostgreSQL. The separate live yield is still unknown. The verification
recipe now tests language expansion and semantic admission explicitly
and reports frozen-index coverage by mode alongside the unchanged cold
score. No query, time, publisher budget or relevance threshold changes.

### December 20 — recheck the original semantic window after a publisher commit

[PR 166](https://github.com/inzyhere/UniversalVideoExtractor/pull/166)
merged only offline tools and their notes at b17ba8a. Its complete tree
matched the tested canonical checkout. The repair absorbed this and the
subsequent design guidance from 7e42aa8 at 9a5fbf1.

[Run 31](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50579003593)
at f9d95f1 passed 217 focused tests and all three regression jobs.
With the same seven web-only submissions from empty, 0/7 first
responses, 4/7 by polling and 3/3 separate delayed reads. Animation
4.780 s, SRK interview 7.029 s, cricket news 13.063 s and ABBA 5.025 s.
Glaciers 35.142 s, guitar 40.153 s and Hindi Python 75.135 s needed
delayed reads. Three serving domains. The same relevance caveats
apply to the animated short and cricket news. Neither primary HTML
yield nor an improvement in end-to-end user latency is established.
All 19 public rows had embeddings. The frozen corpus recovered 5/7
lexically and 7/7 combined in 7–11 ms. The extra Hindi guitar probe
returned the correct lesson. Both glacier translations missed. The
26 WSGI requests passed isolation and revocation with five nonempty
personalized lexical searches.

The live log and gateway code exposed a race. The semantic read started
before the new publication and only the lexical window was rechecked.
Reviewed publisher commit handling, bounded embedding batch and advisory
lock, cursor allocation, WSGI flags, release gates, Android refresh and
the unchanged first-page limit. Capture an event before dispatch. After
a committed embedding write, retry the same empty semantic window once
within the original deadline. No wait on a nonempty response, additional
provider call, database connection while waiting or cursor advance.
The controlled race failed before the fix and passed 15/15 after.
An initial missing mock import in the notification test was corrected.
227 focused checks including pagination and all 1,040 backend tests
then passed on disposable PostgreSQL. The local test used a controlled
embedding reader. Live model behaviour requires a separate run.

### December 20 — test the same independent three-query control

Compared the web input, URL policy, downstream job limits and cursor
tests at e0abd32 and canonical 7e42aa8 to the run 31 trace. One input
returned only one domain for the guitar search while the other failed.
Reuse the existing direct-publisher selection on a single, at most
20-row anonymous search page. Keep 12 deduplicated hints and the same
provider interval, no special-case sites, additional API calls, scraping
or search-term rewrite. A regression exercising leads at 19 and 20
failed on the original adapter and now passes. All 228 focused tests
passed on disposable PostgreSQL including the cursor suite added to the
isolated job. Only the next live measurement can establish the yield.

### December 20 — independent control and node test reliability

[Run 32](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50603548271)
at 5a94403 passed all 228 focused checks and both Python regression
jobs. With no catalogues, animation surfaced after 7.071 s. Glaciers
and guitar only appeared on delayed reads at 35.179 s and 45.205 s.
The first responses were empty. All four admitted records came from
one publisher. The second input failed twice and stayed on backoff.
Two of three lexical reads and three of three combined reads succeeded
on the frozen index. The application smoke passed 18 requests with two
accounts. No evidence of better cold serving from the wider shortlist.

A separate Rust regression failed because overwriting the test prefix
with a fixed value could leave the example unchanged. Audited both
affected tests against 7e42aa8, their production callers and the
isolated recipe. Local retest passed 254/254 on the repair and on the
standalone change. Both targeted tests passed 100 repetitions each.
[PR 168](https://github.com/inzyhere/UniversalVideoExtractor/pull/168)
merged only tests and notes at 2c44c34. The merged tree matched the
tested canonical checkout. No runtime changes or release.

### December 20 — distinguish missing coverage from misleading model matches

Audited the alias, ranking, SQL visibility, gateway and optional E5
paths at fa97543 against canonical 2c44c34, the release constraints and
runs 31–32. Rehearsal had all 95 accepted migration versions and 624
public records from 20 domains without descriptions. A disposable
PostgreSQL 16 copy of that public projection used the ordinary snapshot
importer, 624 local embeddings from the same pinned ONNX model and
the unchanged 0.85 threshold. No production reads for this experiment,
account data, manual service indexing or published dataset.

The 34 evaluator phrases plus the seven web probes returned 0/41
lexically and 4/41 combined. All four top results were unsupported.
An unrelated interview scored 0.891 against a requested person while
one genuine matching title scored 0.890 in a separate title comparison.
Two mixed questions yielded the same refund demonstration. The last
over query yielded a hockey clip. Raising the threshold loses good hits.

Require shared subject evidence on long Latin or mixed-script queries
against Latin titles. Check whole interview name spans on weak semantic
matches, including split/joined words. A bounded consonant comparison
can reject incompatible cross-script matches. It cannot retrieve or
promote a record, alter an outbound query or resolve names uniquely.
Rare spellings can still be missed. Eleven test examples failed before
the change. The first full run caught a short-paraphrase regression.
Keeping unanchored short queries open restored it. All 1,044 backend
tests passed with disposable PostgreSQL. Replaying the 15 combined
result titles across run 31's 19 queries and probes retained all 15.
An offline replay of the 624 rows now returns 0/41 in both modes and
retains 20/20 lexical title controls, one per domain. Combined median
10.42 ms, p95 19.79 ms on this small local sample. This removes four
bad answers without extending coverage. Relevance and cold discovery
remain open.

### December 20 — public hints across different publisher URL schemes

Compared 92f5ae4 and 2c44c34, the failed independent control, provider
budgets, HTML and WAT parsers, URL checks, release rules and frozen
evaluation. The shortlist lost an exact topic match at an opaque
publisher URL behind twelve hints from one host. Public watch links
with only campaign fields were also lost. Both defects reproduced.

When the window is full, reserve at most one exact-topic opaque page
from an unseen publisher by removing a repeated host from the tail.
Remove only entire, unambiguous tracking-only queries from hints.
Preserve rejection of mixed, private, unidentified and duplicate
fields. Keep all publisher validation, nofollow and media checks.
No live publisher metadata is transferred to a different address.
All 234 focused and 158 crawler tests passed. YAML parsing and shell
syntax checks also passed. The isolated diagnostic now distinguishes a
fixed set of adapter errors and adds five read-only probes after worker
shutdown. No extra external submission or time extension.

### December 20 — avoid spending discovery slots on repeated tracked links

Audited the offline publisher inventory, cycle, native frontier,
acknowledgements and Common Crawl selection at 11e3d1d and 2c44c34
against the acquisition and release rules. Reused the existing sample
identity function for direct and observed weak hints before counting
publisher evidence, checking prior native jobs or allocating host
slots. Do not carry session-bearing weak links into review. Exact
source-owned acknowledgements and live validation remain mandatory.

Two new failures reproduced. One assertion initially assumed the
oldest rather than the newest inventory example and was corrected.
With ten campaign aliases, two distinct episode identifiers and two
sensitive fields, three public identities survive. A terminal native
job suppresses the first identity on restart. All 160 tool tests passed.

### December 20 — offline cycle integration

[PR 169](https://github.com/inzyhere/UniversalVideoExtractor/pull/169)
merged the independent local discovery cycle, URL helpers and optional
ordinary sitemap callback at 0229d69. Compared against 2c44c34 before
merging. The tested and merged trees match. The candidate passed 118
tool tests and 888 backend tests on disposable PostgreSQL. The 43
focused checks overlap those counts. Existing callers without the
callback keep their request behavior. No database migration, operator
grant, hosted worker or deployment.

Reconciled the two sitemap conflicts on the repair branch by keeping
its additional declared-video callback and tests alongside the same
ordinary sitemap behavior. The only resulting file changes against
2b0dd8f are the canonical README entry and this record.

### December 20 — shared frontier contention and recrawl verification

Reviewed the leases, job and origin locks, projection, revisit timing,
rate limits, application and worker tests at 60db6e7 and 0229d69.
Run `python -m backend.tests.search_frontier_smoke` on the repair
branch with native PostgreSQL and backend dependencies. It allocates
a disposable database, takes no service DSN, drops all local test data
on exit and uses a five millisecond observation stub. No external
publisher, user account, real cooldown adjustment or service indexing.

The initial experiment hit a valid two-minute host backoff after an
early error. Put the simulated error last on each origin to exercise
all outcomes in one pass. The original backoff remains intact.
Four runs with four processes and three threads per process each
processed 3,072 URLs on 96 hosts, then restarted the processes for
a second pass. No duplicates, missed observations, simultaneous
observations on one origin or accepted stale completions across 24,576
observations. Local rates were 792–837 observations/s including process
startup. These rates exclude network latency and real origin delays.

Each revisit pass changed 768 titles (6 h), retained 1,440 unchanged
records (24 h), withdrew 768 (7 days) and preserved the previous
evidence for 96 transient failures (retry). 2,304 public records
remained and no test row gained general certification. Due dates
were simulated on this test cluster. Long-running independent
publisher throughput and actual freshness remain unmeasured.
All 1,047 backend and 160 tool tests passed locally. The separate
14-request application smoke passed with history isolation and
revocation, and no personalized hits on its empty corpus.


### December 20 — live acquisition and same-publisher child links

[Run 33](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50604921359)
tested 11e3d1d from an empty database with web inputs only. All 234
focused tests passed. The other jobs passed 1,047 backend, 158 crawler,
254 Rust and nine JVM tests. Android compilation was skipped. The
independent live job failed. The submitted queries and time limits
were unchanged. Separate background checks used disposable storage.

| Query | First hit | Evidence from the returned title |
| --- | ---: | --- |
| Independent animated shorts | 5.050 s | Animated short, independent production unconfirmed |
| Glaciers shaping valleys | 35.148 s, delayed | Glacier carving and U-shaped valleys |
| Fingerstyle jazz guitar lesson | 40.165 s, delayed | Guitar lesson with sheet music |
| Shah Rukh Khan interview in Hindi script | 9.045 s | Named guest and interview |
| Python tutorial in Hindi | 70.156 s, delayed | Language and subject both present |
| Cricket highlights | 11.066 s | Local news, match footage unconfirmed |
| ABBA song | 100.145 s, delayed | Artist and exact song title |

No first response contained a result. The three within polling came
from three domains. Three of five FreeSerp attempts returned site
profiles and were correctly rejected. The remaining seven calls used
the other web input. A metered metadata host still had about 67 seconds
left on its cooldown after the last poll. Keep the 90-second reservation.
19 admitted videos had 19 current embeddings. Frozen lexical reads
returned 5/7 and combined reads 7/7 at 8–11 ms. No structural faults.
Read-only probes for a different actor and the three earlier unrelated
topics were empty. Both translated glacier questions missed. The
application passed 26 requests, two account sessions, history isolation,
logout rejection and five nonempty personalized lexical searches.
These are title observations, without playback or blinded judgments.

Compared the queue and three HTML observation paths with canonical
8369149, the gateway, prior release constraints and this log. A verified
page kept cross-origin anchor text but lost its own children's labels.
A background nomination could overwrite the title of an active request.
Two PostgreSQL cases reproduced these failures. Commit 1a4bc02 retains
bounded same-origin anchor text only for routing. It preserves stronger
labels, nofollow and the original URL cap. An unverified child cannot
appear in results. Three focused tests and all 1,050 backend tests
passed. The local four-process check again passed 3,072 first visits
and 3,072 revisits. The live run predated this correction.

Next measure how many independent, on-topic alternatives are ready
while the leading host is cooling down. Keep the original clock,
separate hints from verified results, and include unseen topics.

## Latest observations

### December 20, 2026, targeted publisher checks

[Run 34](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50634405795)
used d74d5cf with three submissions on an empty disposable database.
No first response had a result. The Hindi Python tutorial arrived after
5.067 seconds and a cricket news bulletin after 17.124 seconds. The
glacier video appeared at 50.224 seconds on one delayed read. Zero
structural faults, 16 public videos and 16 embeddings. Both warm readers
returned three nonempty queries. The Hindi and Urdu glacier questions
found the English video. The river and canyon control stayed empty.
The WSGI test passed 18 requests across guest and two account sessions,
including isolation and logout. This is a separate workload from run 33.

The bulletin and a cricket highlights title tied in English, Hindi
and Urdu. In a local replay of both titles, ca6a165 moved the bulletin
below the highlights title in all three languages. An explicit news
request retains its relevance. The second video appeared only after the
original poll window. Footage and match identity were not verified.

The publisher logs recorded 24 self-referential player observations at
one cricket host. The count includes retries. A self-link alone cannot
prove there is a video. Changes aadbb5d and 0e0bad6 require separate
video evidence. The latter can corroborate a matching canonical page
and title using an independent Open Graph player or active video source.
Access restrictions, opt-outs and ambiguous players still take precedence.

### December 20, 2026, independent archive rotation

Compared the lifecycle, publication checks, source schedule, Rust
acknowledgements, link filters and queue behavior with 48b6a49 and PR 161.
The HTML lifecycle could keep unclaimable metadata-only hints until the
24-hour expiry. [PR 174](https://github.com/inzyhere/UniversalVideoExtractor/pull/174)
separates the snapshot reader from database dispatch. Preflight, newly
acquired hints and old checkpoints use one HTML eligibility check.
The online worker retains the official metadata route. A controlled
restart confirmed a new sample at the six-hour boundary and no early
request. The source interval and backoff still apply. The canonical
candidate passed 899 backend and 150 crawler tests, and the updated
repair passed 1,055 backend and 170 crawler tests. Four processes
again completed 3,072 initial observations and 3,072 revisits locally.
These counts measure controlled inputs. Live publisher throughput
and sustained withdrawal behavior remain open.

### December 20, 2026, mixed requests and exact episodes

[Run 35](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50635505307)
used b729155 with the same web-only gateway, empty database, 90-second
publisher reservation and read-only refresh. The four-case diagnostic
included a cricket control and three first-time submissions in this
workflow. The camera request remained local. The other three requests
made six web lookups. There were no seeds or catalogue results.

| Request | First response | Up to 25 seconds | Later evidence |
| --- | --- | --- | --- |
| Cricket highlights | Empty | Highlights title at 11.059 s | Ranked above the bulletin in English, Hindi and Urdu. Match footage remains unverified. |
| How to fix a blurry phone camera | Empty | Empty | The privacy check kept the word “phone” out of external lookups. There was no local answer. |
| Python में list reverse कैसे करें | Empty | Empty | A tutorial at 68.148 s answered the programming task. Spoken language was not established. |
| Suits S01E06 | Empty | Empty | Still empty after 78.094 s. A short scene was insufficient evidence for the episode. |

The live job failed. No structural faults were detected. The worker
produced 15 public records and 15 current embeddings from two hosts.
Frozen lexical retrieval found 1/4. Combined retrieval found 2/4.
Twenty WSGI requests passed account isolation and logout checks.
The run did not establish an additional corroborated player at the
publisher seen in run 34. Do not assume a self-link is a video.

The 1,055 backend, 168 crawler, 254 Rust and nine JVM tests passed.
The 242 focused tests overlap the backend suite. Android Kotlin
compilation passed with the existing compile-only resource. No APK
or on-device test. The client now retains read-only mode once
advertised and checks focus again before applying a delayed response.
The measurement tool excludes responses completed after 25 seconds.

After that run, compared the submitted wording, archived hints,
PostgreSQL predicate, title ranking and semantic fallback. The lexical
lane had required Hindi and Urdu instruction words in an English
title. The local projection now preserves tool, object and task
terms in bounded mixed-script questions. A single spelling error
can match. A semantically related method still needs evidence of
the requested tool. Local comparison against the 15 logged titles
matched the Python lesson in Hindi and Urdu question frames and
with a transposition. The durable index tests also cover a different
tool and mismatched operations. This does not change the live score.
The private-marker policy and episode checks remain in force.

### December 21, 2026, mixed-script verification

[Run 36](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50636959020)
tested 4984977. Python was the only submission on an empty database.
At 3.034 seconds the first response was empty. The next read found a
Hindi list reversal lesson at 5.054 seconds from one publisher.
English mixed with Hindi or Urdu, and a transposition of Python, found
the lesson in both lexical and combined replay. A PHP request stayed
empty. Both indexed videos had current embeddings. Fourteen application
requests exercised two accounts, isolated history and logout. The 1,059
backend, 170 crawler, 254 Rust and nine JVM tests passed. The 246 focused
checks overlap the backend suite. This isolated diagnostic passed.
Its result cannot establish the effect of cooldown alone. Different
titles appeared in run 35 and no broad release check passed here.

The archive reader now normalizes tracking-only page URLs before
evaluating publisher metadata. A malformed URL no longer discards
later links. An explicit single-video iframe may contribute a weak
public watch identity, never a player fetch or a verified row.
Tests on 700fdb1 with these changes passed 902 backend and 150 crawler
checks. All eight live WAT samples finished, with 16 URL-shaped
hints across three newly nominated origins and no strong metadata
hints. No gain in live archive yield was demonstrated.

Resume at stage 1. Find independent corroborated alternatives before a
busy publisher becomes available. Measure automatic acquisition of
previously unseen topics, coverage of local-only requests and actual
time to a relevant result. Keep news and clips separate from the
requested format. Stages 7 and 8 still need judged relevance, device
tests and a coordinated production release.

### December 21, 2026, ready publishers in the demand queue

The gateway can request verification of previously seen titles during
an outage. A comparison of the deployed schema, both demand workers,
the queue and the results in runs 35 and 36 exposed a scheduling gap.
The newest 24 titles could all be from one unavailable publisher. A
future retry could also consume a slot even though enqueue declined it.

In disposable PostgreSQL the old selection missed the only ready URL
with 40 newer titles from one waiting publisher and a separate future
retry. A second case with 25 leased publishers left the worker idle.
Both now pass. Each publisher gets a turn before the cap, with available
work preferred within each turn. The 750 ms timeout, 24 nominations,
retry due times and publisher reservations are unchanged. No hint can
be served without verification. The repair branch also applies the same
ordering to its independent hint queue, tested with 25 busy publishers.

Local tests on 360f6fd with this fix passed 904 backend and 150 crawler
checks. The draft passed 1,062 backend and 170 crawler checks and a
controlled 3,072 initial observations plus 3,072 revisits on 96 origins.
This only helps if another relevant candidate exists. The empty-index
publisher latency and real-world coverage requirements remain open.

### December 21, 2026, archive titles and first-response timing

Comparing the archive reader on 75a3bb6 to the pending queue in #161
showed that a duplicate URL could replace a publisher title with its
path or an unrelated link label. A bare embed could also prevent later
anchor text from reaching the queue. Both source orders failed before
the fix. Prefer Open Graph titles, page titles, permitted link text and
finally path words. Keep labels only for the selected URLs. Preserve the
four-per-host limit, opt-outs and separate publisher verification.

On the canonical branch plus this fix, 907 backend and 150 crawler
tests passed. The draft passed 1,070 backend and 170 crawler checks.
Its disposable PostgreSQL test promoted one matching page after
two overlapping archive samples. Zero unverified documents were served.

In the draft, 5127b38 allows an empty first page to read a publisher
commit while another provider is pending. The original three-second
budget and maximum three follow-up reads remain. A controlled test
took 3.033 seconds before and 73–88 ms over ten repeats after the
change. Ten unrelated wakeups also preserved the intended result.
These timings exclude real network costs. Commit ba8cf3f also lets
an opted-in public web lookup load the fixed oEmbed registry in a
spare slot. The registry request carries no query. Host checks and
the publisher wait remain unchanged. Run 37 tests ba8cf3f, before
the duplicate-label fix. Independent coverage remains at stage 1.

### December 21, 2026, independent queue overlap

After merging #177, compared the two nomination queries, job upserts
and the fingerprint plus watch URL constraint in migration 058. When
the same 24 retained titles also had pending hints, the worker reported
48 promotions, linked only 24 distinct jobs and missed the next
publisher. Excluding that demand's existing links before partitioning
the pending hints recovered all 25 jobs. A second, differently worded
demand independently linked the same 25 without duplicating any work.
Each nomination query retains its own 24-job cap.

In an isolated PostgreSQL check, 63 of 64 origins were waiting. At
10,000, 50,000, 100,000 and 128,000 matching records, two trials each
for retained titles and pending hints consistently selected 24 different
origins including the available one. At 128,000 records the complete
local promotion call took 420–489 ms for titles and 405–472 ms for
hints. No statement reached the 750 ms timeout. These controlled
trials exclude publisher access and do not establish live capacity.

All 1,071 local backend tests passed after this change. Run 37 predates
the archive-label and demand overlap fixes.

### Seven independent searches on December 21, 2026

[Run 37](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50691167528)
tested ba8cf3f with the same seven independent submissions as run 33.
There were no watch seeds, catalogue lookups or preloaded records.
Every first response was empty at 3.015–3.026 seconds. Four submissions
had a result by 25 seconds, compared to three in run 33. Publisher
responses varied, so the change in counts cannot be attributed to one
patch. The acquisition check failed.

| Submitted topic | First visible result | What the title supports |
| --- | --- | --- |
| Independent animated shorts | 9.096 s | Animated short. Independent status unclear. |
| Glaciers and valleys | 33.201 s, deferred | Glaciers carving U-shaped valleys |
| Jazz guitar fingerstyle | 43.180 s, deferred | Fingerstyle guitar lesson |
| शाहरुख खान इंटरव्यू | 7.036 s | Interview naming the actor |
| Python tutorial in Hindi | 78.172 s, deferred | Hindi Python tutorial |
| Cricket highlights | 17.110 s | News bulletin. A different highlights title appeared later. |
| ABBA, The Winner Takes It All | 7.042 s | Artist and song identified |

These are title checks only. Cold hits came from three domains.
After the queue drained, 20 verified public records from four domains
had 20 embeddings. Warm lexical retrieval returned five of seven.
Combined retrieval returned seven of seven at 11–13 ms. Its first
titles were all on one publisher. Two of 14 external lookups timed
out. All eight archive samples completed, yielding nine URL-shaped
hints across three newly nominated origins and zero strong hints.

The 1,066 backend, 170 crawler, 254 Rust and nine JVM tests passed.
The 253 focused checks overlap the backend suite. A separate disposable
worker test completed two waves of 3,072 observations over 96 origins.
The live workload issued 26 application requests, with separate account
histories and rejected revoked sessions. No APK, deployment or device
test was performed. The separate 624-record replay still recovered
20/20 exact-title controls and 0/41 broader queries.

A bulletin alone prevented the Android client's one deferred read.
After tracing the gateway, pending queue and client, ebc7284 keeps
such reports supplementary for sports highlights. Explicit news queries
and titles that identify both formats still work. Replaying the four
early title sets locally retained three. A late cricket replay placed
the highlights title first. A PostgreSQL test verified the deferred
read remains available, with no new discovery request. The updated
draft passed 1,072 backend and 170 crawler tests. The live score above
predates this fix, the archive title repair and queue deduplication.

**Resume at stage 1.** Improve independent publisher coverage while the
leading publisher is unavailable. Measure the time from submission
to the first suitable title on unseen requests. Preserve the 90-second
publisher reservation, opt-outs and original polling deadline. The
production schema remains at 089. Rehearsal 095 and passing unit tests
do not establish release readiness.

### Publisher scheduling and independent discovery

December 21, 2026

[Run 38](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50694732784)
on d3f54ca and
[run 39](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50724612331)
on 0d304d7 each started with an empty database, seven submissions,
14 web lookups, the 25-second polling window and one optional delayed
read. Both failed cold coverage. No first response contained a video.
A time below is the first nonempty gateway response, in seconds.

| Search | Run 38 | Run 39 | Run 39 title check |
| --- | --- | --- | --- |
| Independent animated short films | 5.047 | 5.068 | Animated short, independent status unknown |
| How do glaciers shape valleys | Empty | 38.204 delayed | Glacier flow and U-shaped valleys |
| Jazz guitar fingerstyle lesson | Empty | 48.202 delayed | Jazz fingerstyle guitar lesson |
| शाहरुख खान इंटरव्यू | 7.048 | 9.052 | Shahrukh Khan interview |
| Python tutorial in Hindi | Empty | 78.193 delayed | Python beginners course in Hindi |
| Cricket highlights | Empty | 88.191 delayed | Highlights before the bulletin, footage unverified |
| ABBA The Winner Takes It All | Empty | 9.062 | Artist and song matched |

In run 38 none of five delayed reads returned a video. It indexed
22 public records and 22 embeddings. In run 39 all four delayed reads
returned videos. Each had a newly committed priority-two job. The
worker indexed 19 public records from three domains with 19 embeddings.
Three FreeSerp calls failed in run 39. The top warm results came from
two publishers. Both runs reached 5/7 on lexical replay and 7/7 with
the optional model. The separate late gateway diagnostic is lexical.
The 26 application requests per run confirmed account history isolation
and rejection after revocation. A matching title does not establish
visual content, playback, rights or an independent relevance judgment.

The PostgreSQL reproduction showed that a child discovered several
seconds later could take the next publisher slot once the direct link's
20-second validation window closed. The repair orders a still-pending
direct metadata job behind fresh direct work and ahead of later child
links while the same demand is alive. The 90-second reservation, expiry
timestamps, polling limits and publisher permissions are unchanged.
Publisher responses vary, so two runs cannot isolate the effect size.

The audit traced WAT and live HTML through the watch queue, gateway and
Android read-only refresh. #179 recovers unambiguous head players and
links behind resource entries. #180 isolates malformed anchors while
preserving publisher opt-outs. #181 prevents a late timer from starting
another HTTPS probe. The draft also shares equal child matches among
publishers and can preserve up to three distinct topical pages from
the same bounded web response (8560a3b and c298a96). No player URL
is fetched as a result of those declarations.

The canonical backend passed 911 tests on disposable PostgreSQL and
the tools passed 152 tests. The integrated draft passed 1,082 backend
tests and 172 tool tests. A local four-process exercise covered two
waves of 3,072 observations on 96 controlled origins, including 768
changes on revisit. This measures local concurrency. Live crawl
endurance and sustained index growth are still open.

### December 21, 2026, deployed search inventory

Read-only aggregate queries and a check of the actual Render commit
78aeb62 showed the following. The deployed WSGI gateway selects the
general view for its PostgreSQL reads. Enabling this gateway alone
cannot supply results while the view is empty.

| Database | Migrations | Documents | Domains | General view | Watch origins enabled | Watch jobs |
| --- | --- | --- | --- | --- | --- | --- |
| Production | 89 | 247 | 8 | 0 | 0 | 0 |
| Rehearsal | 95 | 884 | 22 | 0 | 1 | 2 |

Every recorded checksum matched the corresponding accepted migration
digest. The latest document observation in each database was December 14.
The separate rehearsal public metadata view contained 624 records over
20 domains. The proposed release changes admission and discovery
together. Preserve publisher opt-outs and withdrawals. Applying 090–095
alone breaks the deployed readiness contract. No production write,
publisher submission, APK or release was part of this inventory.

### Four independent topics on December 21, 2026

[Run 40](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50725872304)
on a09964a submitted four previously unused queries through the same
gateway. One produced a result in 25 seconds. The two delayed reads
both found titles. None of the first responses had a hit. Eight web
lookups led to six public records from two domains with six embeddings.
Only one publisher supplied the matching videos. Lexical replay
returned 2/4 and combined replay 3/4. Twenty application requests
passed the account checks.

The interview lighting miss exposed a shared retrieval problem. A
verified title about filming a professional interview with one light
was visible inside the polling period. The all-term lexical query
missed the equipment synonym. A separate local replay with that title
as a semantic candidate showed that the guest-name guard also rejected
it. The original run did not log the raw semantic candidate score.

The repair uses the existing concept groups for pending nominations
and title retrieval. It recognizes common names for counted lights,
cameras and microphones in media production requests. The ranker
requires evidence for the action and number with the corresponding
equipment. It does not change the external phrase, grant a new right,
drop guest or episode checks or adjust the model threshold. Local
PostgreSQL tests distinguish an unverified podcast hint from a verified
answer. Negative controls cover a different count, tool, guest and episode.

[Run 41](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/50727437987)
replayed the four submissions on 2009ed4 with no seeds. The first
responses stayed empty. All three delayed reads returned videos. The
25-second gate still failed. The same six public videos were indexed
and embedded. Warm lexical retrieval reached 3/4 and combined retrieval
4/4. Both modes returned no hits on the extra two-lamp and microphone
checks. Twenty application requests passed the account checks.

| Search | Run 40 | Run 41 |
| --- | --- | --- |
| Interview lighting with one lamp | Empty | 7.058 s |
| इंद्रधनुष कैसे बनता है | 19.103 s | 38.126 s delayed |
| Beginner salsa footwork tutorial | 38.187 s delayed | 43.154 s delayed |
| Sachin Tendulkar retirement speech | 43.188 s delayed | 53.189 s delayed |

The last title named the requested speech. Its completeness is unknown.
All eight web lookups in run 41 produced hints, but all four matching
titles came from one publisher. Slot availability and independent
publisher yield remain the bottleneck. The 1,085 backend, 172 tool,
254 Rust and nine JVM regression tests passed. No APK or device run.

### Retained title coverage on December 21, 2026

A separate disposable replay at 2009ed4 imported all 624 public
rehearsal records from 20 domains. No new discovery was enabled. The
standard controls passed 20/20. A second sweep found the corresponding
identity in the first 20 ranked results for **624/624** title submissions.
There were 542 distinct titles. The expected identity was first for
542 submissions. The largest two publishers accounted for 321 records.
All 624 descriptions were absent.

The default 34 probes plus the original seven submissions returned
**0/41**. For each query at least one term or concept group was absent
from the entire title vocabulary. Seventeen had zero overlap. Running
the ranker over all 624 titles without a database shortlist returned no
matches either. This isolates the retained data gap from the live
publisher tests. It does not establish the reason each publisher
omitted a description, or that a description would answer a query.

Reviewing the Rust extractor and live watch parser identified a gap
when the video object omits its description. Draft 397162e can retain
a single matching publisher head description after primary video,
page identity, access and opt-out checks. It requires the same video
title. Conflicting, excessive, unrelated or body-only metadata stays
out. An explicit video description takes precedence, including an
explicit empty value. The two new checks failed before this repair.
All 1,087 backend and 172 tool tests passed locally, plus the
6,144-observation worker exercise. This later change has no live
publisher yield measurement. No historical metadata was backfilled.

**Resume at stage 1.** Measure how many candidate publishers supply
a verified on-topic video before the next reserved metadata slot.
Track opt-outs, permanent failures, inconclusive pages and successful
observations separately. Preserve host reservations and the cold
deadline. Repeat both workloads before a release decision. Rehearsal
and local success alone cannot authorize migrations or deployment.

### December 26 independent discovery

Compared the merged dc81ba0f source to the last #161 head, 6f0eb6af.
The search modules match. The combined tree also has migrations 096
and 097. Traced Android submission, refresh and the single deferred
read through the WSGI gateway, provider shortlist, PostgreSQL validation
queue, HTML and metadata observers, index predicates and final ranking.
The search result contract still permits only verified video metadata.

#### Evidence behind the repair

[Run 42](https://github.com/inzyhere/Mobster/actions/runs/50772558110)
found one of four topics on the first response at 2.985 s. The other
three needed delayed reads. The combined reader recovered all four
from one publisher after indexing. In the separate URL-filter experiment,
[run 43](https://github.com/inzyhere/Mobster/actions/runs/50774005688)
returned 0/4 immediately, 1/4 within 25 seconds and 1/4 on warm replay.
The filtered lookup remains diagnostic only.

* Run 43 had already indexed an interview tutorial using one light, but
  the query used “with one lamp”. The same concept groups now handle
  “with” and “using” for counted tools in queued topics and verified
  titles. “Lighting” can supply the action. A count, matching tool and
  separate action are still required. No outgoing phrase was changed.
* For two submissions in run 43, links discovered on other pages waited
  7 and 15 seconds at the end of polling. Neither had a leading direct
  job or a deferred read. A controlled test reproduced a 60-second
  worker sleep for a slot opening in 18 seconds. An active demand can
  now wake the worker for that slot and get the existing single refresh
  at 25 seconds in this example. Direct work retains priority. The
  90-second reservation, lease checks and original deadlines remain.
* Some pages filled the eight link slots. A local parser test showed
  that eight links to one publisher hid both later publishers. Keep
  their first eligible links by replacing repeated origins from the
  tail. The example retains six original links and two new hosts.
  All eight links still require independent verification.
* The WSGI smoke check still expected a new account to have history
  disabled after #187 changed the default. It now checks the empty
  second account, explicitly disables recording on that account, and
  checks isolation again after logout. No history setting was changed
  in the application.

#### Verification and deployment inventory

The discovery changes at baed505b passed 1,160 local backend tests and
172 search-tool tests. PostgreSQL 16.2 used a disposable authenticated
loopback connection because local Unix sockets were unavailable.
The multi-process check processed two waves of 3,072 simulated
observations on 96 origins. The WSGI smoke passed 16 requests.
[Run 44](https://github.com/inzyhere/Mobster/actions/runs/51879017876)
at 0299fcfe independently passed the same suites, 254 Rust tests and
nine JVM tests. The extra five pool resets overlap the backend suite.

A separate read-only replay compared the PostgreSQL demand predicate
and title ranker before and after on 140 query/run pairs from runs 37, 39,
41, 42 and 43, each against the titles recorded for that run. Both
lighting titles were recovered in run 43. The other 139 outputs were
unchanged. This measures matching on retained text only.

One wall-clock comparison ran the maintenance loop on dc81ba0f and
7b3687f6 with separate disposable databases. A single child job had
an expired polling window, a live demand and an 18-second host wait.
The original worker claimed it at 35.190 s and returned no refresh
hint. The changed worker claimed it at 18.091 s and returned 25 s.
Both claimed it once. Periodic scans were disabled and the test stopped
at the claim, before any network call or document write.

The initial local live attempt returned 0/1. One input returned HTTP
403 and the other finished after the lookup deadline. No candidate
was promoted from that response. The old history assertion then
interrupted the report. Keep that attempt separate from hosted tests.

The first read-only checks on December 26 found 89 accepted production migrations
and 95 in rehearsal, with no ledger mismatches. Production had 247
documents from eight domains, no rows in the deployed general view,
no enabled watch origins and no queued jobs. Rehearsal had 884 documents
and 624 public records. Render reported 52e609de for the API and
78aeb620 for the directory. The API checkout expects 089 and uses the
general view. The consolidated source expects 097. A search-only
upgrade through 095 would leave the consolidated tree unready. No
production or rehearsal writes, rollout, APK or device test were performed.

#### Independent web results on 0299fcfe

Run 44 used separate empty PostgreSQL databases and no catalogues.
The clock starts at the gateway submission. A delayed read is the
client's single follow-up after polling. The warm measurements use
the resulting index, with discovery stopped, and count the original
submissions only. No manual URLs or titles were added.

| Workload | First response | Within 25 s | Successful delayed reads | Warm lexical | Warm combined |
| --- | --- | --- | --- | --- | --- |
| [Four topics](https://github.com/inzyhere/Mobster/actions/runs/51879017876/job/160393736528) | 0/4 | 1/4 | 3/3 | 3/4 | 4/4 |
| [Seven topics](https://github.com/inzyhere/Mobster/actions/runs/51879017876/job/160393736162) | 0/7 | 1/7 | 5/5 | 5/7 | 6/7 |

| Four topics | Earliest nonempty response | Title evidence |
| --- | --- | --- |
| Lighting an interview with one lamp | 7.165 s | One-light interview tutorial |
| इंद्रधनुष कैसे बनता है | 38.120 s delayed | Hindi explanation of rainbow formation |
| Beginner salsa footwork tutorial | 43.151 s delayed | Beginner basics, footwork unconfirmed |
| Sachin Tendulkar retirement speech | 53.156 s delayed | Named speech, completeness unconfirmed |

All eight web lookups returned hints. The worker claimed 132 HTML
jobs across 49 hosts including retries. The logs show 88 inconclusive
observations, 17 withdrawals, four landing pages and 23 failed attempts.
Five metadata claims produced five public records with embeddings from
YouTube alone. All three delayed matches followed a direct nomination.
This sample cannot establish any gain from child scheduling. The
additional “using one lamp” probe found the lighting tutorial. The
two-lamp and microphone probes returned nothing in either mode.
The account check passed 22 requests. The salsa title only appeared
with semantic retrieval in warm testing. The four warm combined reads
took 8–10 ms on this five-record index.

| Seven topics | Earliest nonempty response | Title evidence |
| --- | --- | --- |
| Independent animated short films | 7.068 s | Animated short, independent production unconfirmed |
| How do glaciers shape valleys | 38.189 s delayed | Glacier erosion and valley formation |
| Jazz guitar fingerstyle lesson | 48.181 s delayed | Fingerstyle jazz lesson |
| शाहरुख खान इंटरव्यू | Empty | No verified match, including warm replay |
| Python tutorial in Hindi | 68.165 s delayed | Hindi tutorial |
| Cricket highlights | 73.181 s delayed | Match highlights ahead of a news bulletin |
| ABBA The Winner Takes It All | 83.149 s delayed | Artist and title match |

Thirteen of 14 web lookups returned hints. Of 333 HTML claims on 77
hosts, 210 were inconclusive, 79 withdrew, four led to discovery pages,
29 failed and 11 produced verified observations from Febspot. All eight
metadata observations came from YouTube. All 19 records had embeddings.
The seven warm combined reads took 10–13 ms on this small index. The
account check passed 28 requests. The Hindi and Urdu glacier probes
and misspelled guitar probe returned on-topic titles.

Both jobs **failed the cold requirement**. Each reached just one query
within 25 seconds. The seven-topic sample previously reached three in
run 39. No structural faults were recorded in either job. The title
notes do not establish playback, full relevance or editorial approval.
All eight delayed hits across the two jobs came after direct YouTube
nominations. No measurement here establishes sustained capacity.

#### Follow-up parser check at 7b3687f6

On one host the four-topic job recorded 22 action exclusions on
single-video pages with canonical identity and a main entity. These
are observations, including repeat visits. The seven-topic job recorded
12 action exclusions on another host. The logs contain no action
payloads, so the number of eligible videos is unknown.

The old parser rejected every potential action, including an ordinary
[watch link](https://schema.org/WatchAction) or
[timestamp template](https://developers.google.com/search/docs/appearance/structured-data/video#seektoaction).
Two local fixtures reproduced the loss through the public observer
and PostgreSQL worker. Only one exact self-link or time offset on the
canonical page may now be ignored. The video still needs its own
primary identity, player and thumbnail. The worker never follows or
saves the action. Conflicting targets, access requirements, additional
instructions and unknown actions remain excluded. No rating, license
or general visibility is inferred.

After this change, 1,163 local backend and 172 tool tests passed.
The 16-request WSGI check and two controlled waves of 3,072 worker
observations passed again. Run 44 used the earlier parser. Check for
the fixed `same_page_action` diagnostic and measure resulting public
matches in the next independent workload before attributing a gain.

#### Candidate ordering at 832dd10b

For the Hindi interview request, Firecrawl timed out at 7.102 s.
FreeSerp returned 12 hints from 12 hosts and the dispatcher queued
eight. The worker obtained no matching video. No late or warm read
recovered it. The logs do not establish that any excluded page had
a matching video.

Tracing the web shortlist, demand dispatcher, registration limit and
actual queued URLs uncovered a separate issue. In a controlled test
with 12 equally relevant titles, the initial shortlist retained four
direct watch links, but only three reached the eight new origin slots.
Public discovery now uses direct or structured hints as a tiebreaker
before the existing stable ranker. All four reached the queue with
the same budget. A stronger title on an opaque path still won. Neither
the provider response nor the serving order is changed. The test
created zero search documents.

At 832dd10b, all 1,165 local backend and 172 tool tests passed along
with 16 WSGI requests and 6,144 controlled worker observations. This
second follow-up also postdates the hosted measurement.

**Resume at stage 1.** Repeat both web samples together on the next
combined verification. Measure the share of tied watch candidates
that reach a publisher, how many produce verified on-topic videos
before the next metadata slot, and the effect of losing one discovery
input. Verify the Hindi interview alongside unrelated unseen queries.
Keep the single deferred read, 90-second publisher reservation,
independent evidence and existing 25-second deadline. Production
activation and all later sign-offs remain open.

#### Combined source verification on December 26

[PR 193](https://github.com/inzyhere/Mobster/pull/193) landed at
2e8597cc. The tested and merged trees matched. Both Render services
retained their previous deployments.

With FreeSerp alone, the Hindi actor interview and a new question
about filming in natural window light returned 0/2 locally. The web
lookups took 9.858 and 10.079 seconds, beyond the eight-second limit.
A separate diagnostic allowed up to 12 seconds in that test process.
It queued eight candidates per request but all 16 publisher attempts
failed DNS resolution. Both trials passed the 18-request WSGI check.
The longer wait did not improve coverage and was discarded.

[Run 45](https://github.com/inzyhere/Mobster/actions/runs/51882209481)
at 66a9472a kept the merged application, workloads, call budgets and
deadlines. Only the isolated test tooling changed. After workers stop,
`--trace-yield` on web-only runs counts distinct input URLs also
seen as jobs, public documents or delivered results. Separate counts
cover URLs absent from the inputs. The groups use exact URLs across
one run, so neither causal attribution nor unique video counts can
be inferred from a match. This diagnostic emits only counts.

The consolidated run passed 1,165 backend, 174 crawler tool, 254 Rust
and nine JVM tests, plus 16 application requests and two controlled
worker waves totaling 6,144 observations. No APK or device run.

| Sample | First response | Within 25 s | Successful delayed reads | Warm lexical | Warm combined |
| --- | --- | --- | --- | --- | --- |
| [Four topics](https://github.com/inzyhere/Mobster/actions/runs/51882209481/job/160403963399) | 1/4 | 1/4 | 3/3 | 3/4 | 4/4 |
| [Seven topics](https://github.com/inzyhere/Mobster/actions/runs/51882209481/job/160403963757) | 0/7 | 3/7 | 4/4 | 5/7 | 7/7 |

| Sample and URL group | URLs | Jobs | Public at end | Delivered within 25 s | Delivered on delayed read |
| --- | --- | --- | --- | --- | --- |
| Four, metadata only | 26 | 18 | 5 | 1 | 3 |
| Four, direct watch paths | 15 | 13 | 0 | 0 | 0 |
| Four, other page paths | 41 | 32 | 0 | 0 | 0 |
| Four, landing pages | 14 | 7 | 0 | 0 | 0 |
| Four, outside inputs | 37 | 37 | 0 | 0 | 0 |
| Seven, metadata only | 44 | 29 | 7 | 1 | 4 |
| Seven, direct watch paths | 35 | 30 | 3 | 2 | 1 |
| Seven, other page paths | 59 | 46 | 0 | 0 | 0 |
| Seven, landing pages | 26 | 11 | 0 | 0 | 0 |
| Seven, outside inputs | 244 | 244 | 22 | 0 | 0 |

Lighting reached the first response at 2.547 s. The first Firecrawl
lookup took 314 ms, down from 3,011 ms in run 44, so the timing change
cannot be attributed to the code. The rainbow, salsa and speech results
took 38.132, 48.177 and 58.181 s. All five public documents were from
YouTube. Of 134 HTML attempts on 48 hosts, 87 were inconclusive, 18
withdrew, two reached landing pages and 27 failed. All 22 action
exclusions remained. There was no observed recovery through the new
action check on this sample. The 22 application requests passed.

| Seven topics | Earliest response with a result | First title evidence |
| --- | --- | --- |
| Independent animated short films | 5.081 s | Animated short, independence unconfirmed |
| How do glaciers shape valleys | 33.217 s delayed | Glacier erosion and valley formation |
| Jazz guitar fingerstyle lesson | 43.211 s delayed | Fingerstyle jazz lesson |
| शाहरुख खान इंटरव्यू | 7.043 s | Dailymotion interview with the requested guest |
| Python tutorial in Hindi | 78.210 s delayed | Hindi tutorial |
| Cricket highlights | 88.207 s delayed | Match footage title ahead of the news bulletin |
| ABBA The Winner Takes It All | 5.027 s | Gan Jing World cover by another performer |

All 14 lookups completed. The input that timed out on the interview in
run 44 responded in 384 ms and included Dailymotion. The interview also
matched English and Urdu probes on warm replay. For ABBA, the artist
and title match ranked first only on the later replay. A cover counts
as a response but cannot establish satisfaction of that request.

Of 303 HTML attempts on 79 hosts, 170 were inconclusive, 76 withdrew,
five reached landing pages, 27 failed and 25 produced observations.
All 14 successful same-page action checks came from Gan Jing World.
The public view held 14 videos from that host, ten from Febspot, seven
from YouTube and one from Dailymotion. At shutdown 31 of 32 had current
embeddings. All 28 application requests passed. The warm combined reads
took 14–16 ms on this small sample. Both web checks failed the 25-second
requirement. No structural faults were recorded.

#### Later production and integration check on December 26

The API was subsequently deployed at 163206c8, which includes PR 193.
The directory remained on 78aeb620. The newer API uses the public view.
Both production and rehearsal matched all 99 migration checksums.
Production had 250 documents on nine domains and 214 public records on
seven domains. One domain supplied 156 of them. There were nine enabled
watch origins and 53 watch jobs. Rehearsal had 624 public records on
20 domains. This supersedes the earlier deployment inventory.

Guest GET requests to the configured Android API used `kind=refresh`
to read existing results without submitting demand. “Interview with
Kim Cameron” returned its one expected record. The Hindi actor interview,
Python tutorial in Hindi and cricket highlights returned zero. Each
completed request returned HTTP 200 and matched the guest response
format. The actor request needed a second connection after an eight-second
timeout. These checks measure existing coverage only.

Render listed the search gateway variable but did not list
`MOBSTER_FREE_URL_DISCOVERY` on the API service. With its default value
the two web inputs used for isolated verification are absent. No
production settings were changed. Check effective grants, cost and
query disclosure before any change to production discovery.

Compared the 113 files changed between 2e8597cc and 108bbdf7 with the
pending tooling and documentation changes. The sets are disjoint.
Reviewed search routing, saved state, Shorts handoff and the WSGI
contract. On the combined checkout, 1,189 backend tests, 174 search
tool tests, 16 application requests and 6,144 controlled worker
observations passed. The live samples above ran before these independent
Android and backend updates. No device or APK verification was performed
as part of this search check.

**Stage 1 remains open.** The next measurement should distinguish
ready publisher slots from content that never qualifies. Track which
newly discovered URLs help a subsequent unseen query. Check the one
missing embedding after a normal refresh. Preserve the 25-second limit,
publisher reservations, access restrictions and independent evidence.

#### Publisher slots and field queries on December 26

Audited the roadmap, release and replacement notes, run 45, demand
and refresh paths, durable validation, public views, publisher limits,
semantic worker, Android polling and web refresh on b168bc28. The 113
files changed between 2e8597cc and 108bbdf7 are outside this change.
No client, schema, publisher interval, result admission or deployment
change. The web client still relies on manual refresh.

On disposable PostgreSQL, two retained titles and a saved crawl hint
for one metadata publisher all took leading priority for one request.
They now share one lead with fresh nominations. Other candidates
remain queued. A different topic can take the next available turn.
The strict worker could only claim one of three promoted jobs. Both
shortlists now apply its origin filter before limiting the result set.

In a controlled PostgreSQL and pgvector experiment with a stub encoder,
one late commit left 31 of 32 test records embedded. Restart recovered
the last record automatically, even before this repair. In a separate
case, another connection held the embedding reservation during the
initial scan. Releasing it left 32 of 33 embedded after three seconds.
The dispatcher now schedules one retry after one second, with no
sleeping worker or held database connection. The final repeat reached
33/33 in 1.095 s. Persistent contention alone did not schedule a third
attempt. This experiment cannot identify the cause of run 45's gap.

The isolated verifier now counts the outstanding jobs for the current
demand immediately after the last timed response. It compares exact
URLs against the delayed read. A missing link might already have
committed. A ready link might never qualify. Separate read-only probe
counts exclude normalized submitted queries and count distinct result
URLs, including those absent from the web inputs. These diagnostics
make no extra provider calls and do not establish relevance.

[Run 46](https://github.com/inzyhere/Mobster/actions/runs/51919021218)
at 8192d7db repeated the four field submissions from run 35. It
started without video records, used six web lookups and made no
catalogue requests. No first response contained a result. Only one
of four submissions returned a video within 25 seconds, so the
[live job](https://github.com/inzyhere/Mobster/actions/runs/51919021218/job/160521595352)
failed. Both delayed hits matched exact pending URLs that were waiting
for a publisher slot. They remain outside the cold score.

| Submission | Earliest result | Evidence |
| --- | --- | --- |
| Cricket highlights | 5.059 s | India vs Sri Lanka match highlights title |
| Blurry phone camera | Empty | Privacy policy kept the request local. The index had no answer. |
| Python में list reverse कैसे करें | 73.199 s | Hindi list reversal lesson title |
| Suits S01E06 | 78.128 s | Season 1 episode 6 title and identifier |

The titles do not establish spoken language, full episode availability,
playability or rights. The worker produced 18 public documents and 18
current embeddings across Febspot and YouTube. Of 24 distinct extra
read-only probes, five returned results on four distinct URLs in each
mode. Two URLs were also delivered during the measured submissions.
None of the 13 public URLs absent from the web inputs appeared in the
extra probe results. The 22 application requests had no reported
isolation failures. The separate jobs passed 1,192 backend, 176 tool,
254 Rust and nine JVM tests. The 300 focused tests overlap these suites.

**Correction to run 46.** The raw warm aggregate reported 4/4 because
the episode also appeared in the additional probes. Both modes actually
returned results on 3/4 submissions. The verifier now compares each
submission with its own cold response and skips repeated probe phrases
after normalization. Replaying the recorded rows confirmed 3/4 for
both modes and left both run 45 samples unchanged. The 25-second score
was unaffected.

Two subsequent source changes were checked locally. The existing
private markers `मेरा` and `मेरी` end in vowel signs. The word boundary
test missed them next to a space or at the end of a phrase. Exact token
matching now supplements the original checks. All 384 synthetic marker
cases stayed local, including 16 previously missed. No prior rejection
was lost across 8,281 surrounding character combinations. The second
change retains a later caption or title for an unlabeled thumbnail link
even when the eight-link shortlist is full. A PostgreSQL test confirmed
that the caption can route a later search to the right validation job.
The ninth link and nofollow text were excluded and only the verified
parent was publicly visible.

On the final source, 1,194 backend tests, 179 search tool tests,
16 application requests and 6,144 controlled worker observations
passed locally. No repeat external run for the subsequent fixes.
The recorded field timings apply only to 8192d7db.

**Stage 1 remains open.** The next coverage check should measure
how often retained captions can route an unrelated later submission
to an independently verified hit. Track the concentration by publisher
and the benefit of background discovery for local-only queries. Keep
the privacy filter, publisher reservations and original deadline intact.

#### Beta deployment on December 26

The production API went live at `71acd172` on the existing free service.
The rollback revision is `163206c8`. The backend delta was four search
modules and two test files. No migration, new provider permission,
directory deployment, Android build or change to the main website was
part of this API release.

Both `/health` and `/ready` returned HTTP 200. The read-only exact-title
control returned the same video identity before and after deploy. A
submitted cricket highlights request initially had zero results and a
later read-only refresh returned two Archive.org records. The check
did not time the first available hit or establish general coverage.
Run 46's cold miss remains recorded above.

A later deployment moved the API to `4a59eeb6` and the directory to
`ccea86b6`. The API revision includes the beta and retains the same
search gateway, demand, publisher, frontier and watch modules. Check
the live revision again before selecting a rollback target. Preserve
later independent releases.

#### Publisher queue release on December 27

At 08:15 IST a read-only snapshot found 172 due Archive.org jobs whose
age and priority would place them ahead of a newly submitted direct
check under the old two-hour maximum time bonus. This was an ordering
comparison. The publisher was on cooldown, so those jobs could not all
run immediately. The source audit covered the release policy, existing
clients and API, validation deadlines, current leases and migration 058.

[PR 239](https://github.com/inzyhere/Mobster/pull/239) changed only
`video_frontier.claim` and its tests. A job linked to a live search
outranks the background backlog within the existing validation window.
Direct checks precede links found on another page. Only previously
eligible untried metadata jobs keep priority after polling ends, and
only until the demand expires. Background jobs keep their weighted
ordering. Source grants, cooldowns, due times, leases, withdrawals,
provider configuration and database schema are unchanged.

**Local verification.** Three of four new tests failed before the fix.
All four passed after it. The full runs passed 1,261 backend tests and
179 search tool tests with no skips. In a separate disposable PostgreSQL
check with 8,000 queued jobs, eight simultaneous workers claimed one
active job from each of three available publishers. Five returned idle,
and the fourth publisher remained on cooldown. After expiry its oldest
eligible background work won. This checks selection and exclusion, not
sustained throughput under continuous user demand.

**Production verification.** The existing free API went live at
`b648258d` at 08:23:57 IST. The prior API revision was `4a59eeb6`.
If a critical regression requires rollback, first check for newer releases,
restore the previous verified API revision and repeat the health, readiness
and search controls. No web, directory or Android rollout was needed.

- Both health routes returned 200 before and after deployment. The four
  cricket highlights URLs matched in order. The withdrawn interview
  remained absent. The web refresh returned the same four cricket videos.
- The public index held 189 records on six domains before the probe.
  The term pair “identity management” had no full title-token match.
  The guest site returned one existing related result in 6.74 seconds.
  A separate refresh about 33 seconds after submission returned four.
  Three new title matches came from Archive.org and FairTube. At 08:25
  IST the public view held 192 records on seven domains.
- On a busy publisher, 24 matching jobs entered active validation while
  hundreds of older jobs were due. A match was running within the polling
  window. The first three observed completions increased the withdrawal
  count. The three new results came from other publishers, so their arrival
  does not establish a latency improvement from queue ordering.
- The service logged two maintenance deferrals in the first two minutes.
  This warning also occurred before deployment. The log omitted the cause.
  Watch background progress and measure sustained demand, publisher yield
  and the time to the first relevant video separately.

This was a targeted live check on an existing index. It leaves the
independent cold coverage score and all unfinished milestones open.

#### Home feed recovery on December 27

The previous API worker restarted at 10:43:44 IST and served Home seven
seconds later. At 10:55 IST the index held 318 records on seven domains.
The queue had 1,795 due checks, no active checks and several publishers
ready to run. The worker only started on a submitted search or an
authenticated maintenance request. A search subsequently resumed work.

Two earlier deferrals coincided with an exiting process. Another came
from the active worker and its cause is unknown. The earlier message
did not include the failing step. Check the instance and shutdown times
when investigating a warning.

[PR 241](https://github.com/inzyhere/Mobster/pull/241) reuses the locked
worker start after a successful Home GET finishes. It passes no request
data, creates no search and leaves an existing worker's wait intact.
Other surfaces, creator pages, health checks and read-only search
refreshes do not start maintenance. A failed periodic scan no longer
delays queued checks. A failed refresh future is released before its
exception is read. Deferrals identify the step and exception class
without recording error text, queries or credentials.

**Verification.** Four of five new tests failed on the previous revision.
All five passed on the candidate, including 16 concurrent Home requests
and a failed initial scan against isolated PostgreSQL. The full suites
passed 1,266 backend tests and 179 search tool tests without skips.

**Live check, IST.** The existing free API deployed `9811fdc5` at 11:02:56.
Before the Home request the public view held 323 videos on nine domains
with no running watch jobs. The new process returned three Home items at
11:03:05. Two new watch leases were active three seconds later. The first
new public observation arrived at 11:04:00. A read-only exact-title check
through the web beta returned the same URL and title in first position.
By 11:04:34 the public view held 325 videos on nine domains, with two
public observations and nine withdrawals since Home. Logs showed no
new search submission or external maintenance trigger in that interval.

Health and readiness returned 200. Read-only searches retained four
cricket and eleven identity management results. The withdrawn interview
was absent. These checks establish recovery on a running API. A sleeping
service still needs real traffic. Broad relevance and sustained growth
remain open. No cron, paid infrastructure, schema change, client update
or provider permission change was introduced. The prior API revision is
`b648258d`. Check for newer releases before rollback and repeat the
health, feed and search controls if restoring the prior version.

#### Public web search on December 27

The existing [FreeSerp Global API](https://freeserp.ai/docs.php) adapter
was missing its production grant. At 11:21:51 IST the free API service
deployed `ff127af3` with `MOBSTER_FREE_URL_DISCOVERY=freeserp`. The
previous API revision was `9811fdc5`. The only source difference was
documentation. The API service setting controls this release. Mirror it
in the API section of `render.yaml` for future deployments.

Only eligible submitted phrases with insufficient local coverage reach
the external search inputs. The heuristic privacy filter cannot catch
every sensitive phrase. Omit personal details. The gateway sends no
account, location or history. Suggestions and refreshes stay local.
FreeSerp supplies candidate links. Publisher checks, withdrawals and the
existing video ranker still govern which videos can appear. The adapter
uses no credentials, rejects site-profile fallback and shares one
reservation per five seconds across workers. No paid provider, migration,
additional service or Android release was enabled.

The guest site returned four cricket results in the same order at the
top and kept the withdrawn interview absent. Both health routes returned
200. New submissions reserved FreeSerp, Archive and Sepia together.
Active watch origins rose from 15 to 23 after the Hindi Python request
and to 31 after the SRK request. Eight of the first jobs matched hosts
in an independent FreeSerp response. Pending checks are not results.

| Guest submission | First response | Last read within 25 s | Later read at about 14:00 IST |
| --- | --- | --- | --- |
| python tutorial in hindi | 0 in 10.87 s | 0 at 24.34 s | 0 |
| SRK interview | 0 in 7.73 s | 0 at 22.59 s | 0 |
| ABBA | 0 in 6.99 s | 3 at 23.09 s | 4 across Archive and p.eertu.be |
| how to tie a bow tie | 0 in 11.35 s | 2 at 23.91 s | 5 across Archive and YouTube |

The combined public view grew from 379 records on nine domains before
deployment to 509 on 17 domains at 13:58 IST. Other traffic, the crawler
and the two original inputs were active. These totals cannot establish
FreeSerp's individual contribution. The separate empty-index check for
Hindi Python found 12 candidate hosts in 10.747 seconds, after the
eight-second background cutoff. A separate ABBA check returned site
profiles and the following SRK lookup respected backoff. All three
isolated searches missed. Production logged two FreeSerp lookup deadlines
and two adapter errors between deployment and 14:03 IST.

The new PostgreSQL regression uses the production provider registry
with controlled responses. It checks private input, suggestions, refresh,
deduplication and the transition from hint to verified publisher title.
1,267 backend and 179 search tool tests passed. The guest disclosure names
the three query recipients. PHP lint, 18 gateway checks, four JS tests
and Chromium checks at 360 and 1280 pixels passed locally.

To roll back this grant, check for later configuration changes, remove
only `freeserp` from the API setting and redeploy. Preserve other grants
and repeat the health, withdrawal, known-video and submitted-search checks.
Restoring the old commit alone leaves the service setting in place.

#### FreeSerp response time on December 27

[PR 243](https://github.com/inzyhere/Mobster/pull/243) recorded the grant,
tested publisher admission and named all three recipients on the guest
site. The hosted entry point matched the merged file, and the HTTPS
response included the updated notice.

Two production lookups hit the eight-second background deadline. Give
FreeSerp a ten-second socket timeout and a twelve-second background
window measured from the same start as the other inputs. Other inputs
retain eight seconds. Ready results still stream immediately. The client
gateway still waits at most three seconds for discovery on a cold miss.
Database and network overhead can make the full request slower. No new
calls, retries, providers or changes to publisher pacing.

Both deadline cases failed on the previous code. In the regression test,
the 10.747-second response reached validation and the 12.5-second
response was dropped. An isolated real FreeSerp lookup for the Hindi
Python request completed in 10.490 seconds and queued eight of twelve
links. All eight direct publisher lookups failed DNS resolution in the
local runner. That cold coverage check still failed with zero results.
The 1,268 backend tests, 179 search tool tests and 16 isolated application
requests passed. The API rollback revision before this change was
`ff127af3` with the FreeSerp grant enabled.

**Deployment check.** The API went live at `7be2e996` at 14:09:22 IST.
Health and readiness returned 200. The first two titles and URLs and the
total counts for cricket highlights (four) and tying a bow tie (five)
matched the previous deployment. The withdrawn interview stayed absent.
ABBA still had four results. Three watch deferrals coincided with the
old process shutting down. Three watch jobs were active on a later check.

The Hindi Python tutorial query still had zero results after 62 seconds.
SRK interview had zero after 54 seconds. Two FreeSerp adapter errors
occurred during overlapping live traffic. Logs showed only the exception
class, so the specific errors and which requests caused them remain
unknown. The provider cooldown was active. A read-only search for
“Python in Hindi” returned one verified course. With “tutorial” added
the result was absent. Keep this matching issue separate from provider
availability. At 14:11 IST the public view contained 515 videos from 18
domains. The 126 active watch origins include sites with no eligible
videos. Broader reliable coverage remains open.

## Tutorial search on December 27

At 14:27 IST, the public index had 553 videos from 19 domains. The
FreeSerp failure count had returned to zero. A football highlights
search had two results after 11.52 seconds and seven on a later read
across Archive, PeerTube and YouTube. The provider counters do not
identify which provider discovered a particular result.

The guest search for “Python in Hindi” found one verified YouTube video.
Adding “tutorial” returned zero. A read-only check of the public index
confirmed that the title said “Full Course” and neither the title nor
publisher description contained “tutorial”.

For ordinary tutorial searches, also retrieve titles containing the
phrase “full course” and every other requested concept, including any
language. Keep literal tutorial titles and known aliases ahead of this
fallback before pagination and in the final ranking. A course match
alone remains below the threshold for satisfying discovery demand.
Suggestions, numbered requests, outbound query text, publisher rules
and the public index schema are unchanged.

The previous version failed both the ranking and PostgreSQL regressions.
The fixtures use other subjects and include a different language,
nonadjacent words, description-only evidence and single-result pages.
The candidate passed 1,269 backend tests, 179 search tool tests and
16 isolated application requests.

[PR 246](https://github.com/inzyhere/Mobster/pull/246) shipped on the API
at `dc6b48be` at 14:30:47 IST. The public site's read-only refresh returned
the same YouTube course for “python tutorial in hindi” and
“python ट्यूटोरियल हिंदी”. The Urdu query and the withdrawn interview
returned zero. A fresh Hindi submission returned the verified course in
4.55 seconds and started discovery. A later read also found a second
course on Archive. All three providers reserved a slot and their failure
counts stayed at zero on the subsequent check.

Football highlights returned eight videos across Archive, PeerTube and
YouTube. Cricket highlights returned four, ABBA four and the bow tie query
five. SRK interview still returned zero. The public view had 551 videos
from 19 domains at 14:31 IST. These counts change as the crawler runs.
They do not establish broad coverage or identify the discovery source.

Health and readiness returned 200. One watch deferral occurred during
the deploy transition. A later check found an active watch lease. If a
rollback is needed, check for subsequent releases, restore the API at
`7be2e996` with the existing discovery grant and repeat the health,
readiness, withdrawal and guest search checks. No schema change.

## Repeat web searches on December 27

A repeat submission could spend most of its 12 places on pages that
the queue could not schedule. An independent FreeSerp check for
“SRK interview” with a 30-page diagnostic limit produced 11 nominations.
A read-only comparison found seven exact URLs already deferred in the
live queue. Five were awaiting retry and two were withdrawn. Replaying
the response and these waits in a disposable database raised the number
of candidates available for checks from four to six. Neither additional
link counts as a verified result.

Keep relevant alternatives from the same response in memory until
nomination. Only a full shortlist with alternatives needs the extra
database read. Skip disabled sources and URLs that cannot be scheduled.
Preserve valid deferred metadata requests. The queue still checks access
and due times under lock. If the read fails, use the original list.
Keep the production page size at 100, shortlist at 12 and new HTML
origins at eight. No extra search request, query recipient, paid key,
migration or change to serving relevance. The API logs a fixed
`profile_fallback` label when the service supplies site profiles.

The regression failed before the change. Local checks passed 1,272
backend tests, 179 search tool tests and 16 application requests.
A separate live FreeSerp-only request against an empty index returned
site profiles after 6.555 seconds. Coverage failed with zero results.
Rollback target for the API is `dc6b48be`.

### Production results on December 27

[PR 248](https://github.com/inzyhere/Mobster/pull/248) went live at
`322cfea8` at 14:56:24 IST. Six new jobs matched URLs from the independent
response, including two alternatives outside the original nominations.
The two alternatives ended up withdrawn or waiting to retry. The guest
search for “SRK interview” remained empty after 50.2 seconds.

For “JavaScript tutorial”, the first response took 7.69 seconds and
returned zero. Refresh showed one video at 13.43 seconds and three by
24.36 seconds across Archive and PeerTube. FreeSerp returned site profiles
during this submission. The three results cannot be credited to FreeSerp.

At 19:41 IST the public index had 2,063 videos from 23 domains, up from
599 across 20 domains at 14:58. Two adult sites accounted for 1,187
videos (57.5%). Archive and tv.404again.com together accounted for 255.
The mix is concentrated. Index size alone does not establish query
coverage or identify which change produced the growth.

Guest reads found 15 ABBA results, eight football highlights, four
cricket highlights, three JavaScript tutorials and two Hindi Python
tutorial results. Both spellings of the SRK interview request missed.
The withdrawn interview stayed absent. During worker startup the first
search took 26.71 seconds and the health and readiness probes timed out.
Both probes returned 200 on retry. After a fresh submission the queue
showed three active watch leases. Track cold latency and the share of
searches returning relevant videos alongside publisher diversity.

### SearXNG Videos on December 27

The free API runs [SearXNG](https://github.com/searxng/searxng/tree/34c191342322802232b0769e07c3bf5c48e22a93)
in a [standalone CLI](../search-engine/searxng_videos.py) with Dailymotion
and Sepia Search. The CLI uses the upstream video engines and ranking.
It replaces the separate Sepia lookup for eligible submissions. FreeSerp,
Archive and automatic indexing continue. External titles and links can
nominate a video. Only publisher evidence can make it searchable.

Initialize with `git submodule update --init search-engine/searxng` and
install `backend/requirements.txt`. Keep the mirrored Python pins in sync.
The CLI and upstream search code are available under AGPL-3.0-or-later.
Publish both source links and the updated guest notice before enabling
`MOBSTER_FREE_URL_DISCOVERY=freeserp,searxng`. The subprocess receives
only the bounded public phrase over stdin, minimal transport settings
and a 60 second background deadline including initialization. It runs without API keys or a separate service.

Test from a disposable database with
`python search-engine/tools/verify_real_discovery.py --web-only --web-input searxng --query "SRK interview" --trace-yield`.
Check the deployed API separately for submitted and refreshed results.
To disable metasearch, restore `MOBSTER_FREE_URL_DISCOVERY=freeserp` and
redeploy the API. This restores direct Sepia discovery with no schema change.

The initial deployment at `74293ca7` timed out repeatedly at 11 seconds on
Render before publisher verification. The background process now has
room for Python startup outside the application checkout. Each upstream
request still has eight seconds. The HTTP deadline is unchanged. When
the local slot is occupied, the next search skips this input without
penalizing it as an upstream failure.

### SearXNG production checks on December 27

[PR 250](https://github.com/inzyhere/Mobster/pull/250) shipped at
`74293ca7`. The guest notice and the plain-text CLI source matched
the repository before the API grant changed. The pre-release guest
read for “SRK interview” had zero results. There were no Dailymotion
videos in the public view at that check.

[PR 251](https://github.com/inzyhere/Mobster/pull/251) shipped at
`6bb3a7a2` at 20:09:18 IST on the existing free API. Health and readiness
both returned HTTP 200. No schema or APK change was required. This
revision passed 1,277 local backend tests with disposable PostgreSQL,
179 search tool tests and four web core tests. The Render build skipped
144 tests, so the PostgreSQL coverage comes from the local run.

In an empty disposable database the SearXNG-only check returned ten
Dailymotion leads for “SRK interview” in 6.41 seconds. The normal local
transport could not resolve publisher DNS. A separate diagnostic used
the environment HTTPS proxy and the downloaded public oEmbed registry
with the same publisher checks. One worker turn confirmed metadata for
“SRK interview after surgery” and the guest refresh returned that video.
The production transport is unchanged.

The first runtime on this revision started SearXNG from scratch.
It timed out on the live API even with 35 seconds for the process.
A refresh returned 503 during a worker restart. The API subsequently
answered again. The free instance was using most of its 0.15 CPU
allocation. Retain the shared failure cooldown across deployments.

The follow-up keeps one isolated CLI per active worker. The existing
discovery startup begins imports without a query or a listening port.
The same process handled two local searches in sequence, returning ten
links for “SRK interview” and twenty across seven hosts for “ocean
currents”. A single outstanding request and a bounded pipe prevent
response mixing. On timeout the child and its pipes are discarded.
