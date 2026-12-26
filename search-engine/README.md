# Mobster Search Engine

This directory is an isolated, standalone search-engine project for Mobster.

The [video search API beta](../docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md#beta-deployment-on-december-26)
uses the Mobster gateway and verified public index. This Rust node has
its own deployment lifecycle. Follow the [parallel release policy](../docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md#release-policy)
and [beta checklist](AUTONOMOUS_SEARCH_RELEASE.md#beta-release-checklist).
Continue measuring coverage and latency after each stable release.

## Non-negotiable constraints

- Zero expenditure: no paid APIs, hosting, storage, subscriptions, trials that require payment details, or surprise billing.
- No Render dependency.
- No search workload, index storage, or crawler work on Mobster users' phones.
- No dependency from video playback, downloads, authentication, or the existing Mobster backend on search availability.
- One stable search API contract. Multiple independently operated nodes may implement that same contract.
- Performance and coverage must be measured before a live endpoint is connected to the Android client.
- The Android client reads `MOBSTER_SEARCH_API_BASE_URL` from a Gradle project property. Leave it unset until a secure, reachable, authenticated/rate-limited service exists; the current loopback-only node cannot serve Android devices.

## Current direction

Investigate a federation of complete search nodes rather than a single central index or a DHT-partitioned global index.

Each node owns its crawler, durable document archive, local full-text index, ranking, and HTTP API. Trusted nodes can exchange immutable crawl shards and answer federated queries. The Mobster client uses one API contract and can query a changing set of healthy nodes.

The source includes a local crawler, WARC archive, Tantivy index and loopback API. It also includes a continuous single-worker crawler command and safe index rebuild from WARC. Peer federation is implemented in source for signed challenge-response, signed search requests/responses, DNS-pinned HTTPS transport, explicitly trusted peers, bounded fan-out and reciprocal-rank fusion. It is not publicly reachable: the node rejects non-loopback binding, no live peer or production seed directory is configured, and shard replication is not implemented. A standalone directory server binary now exists in source but has not been deployed or independently verified. The Android Web tab has a native client scaffold, but no public HTTPS endpoint is configured. Source implementation is not proof of compilation, test execution, production readiness or global coverage.

## Primary video evidence in crawler snapshots

On 2026-12-20 we traced WARC replay, video metadata extraction, the primary
marker and the snapshot reader against the canonical branch at 11ffd129
and the search repair at 365f330. Two regression tests reproduced false
evidence from HTML comments and example markup. A shared element walk now
keeps comments, template contents, quoted attributes and raw text out of
video evidence, titles, posters and Open Graph page types. A real JSON-LD
script is still parsed within the existing size limit. Single-video checks
also distinguish video sources from audio, picture and profile pages.
Snapshot rows can carry an optional bounded description. The existing
reader accepts the additive field.

All 236 search-node and 18 directory tests passed on the isolated canonical
change and on the repair branch. This checks local admission and export.
It does not establish live query coverage, publisher rights, safety
classification or deployment readiness. Search rollout stays separate.

## Sampling public watch URLs from retained partitions

The offline Common Crawl sampler supports a bounded second pass over a
completed partition. The original sample remains intact. It excludes
previously sampled identities before balancing by domain. Fragments
and known tracking parameters do not consume extra slots. Public video
and part identifiers remain distinct. Known credential fields exclude
the URL. A candidate still needs independent live verification.

Resume and cache reads validate the same rotation checkpoint, expected
partition names and seed files. Temporary download failures retain the
partial file and expose a retry delay. The caller remains responsible
for scheduling retries. No service, database or recurring job is enabled
by these helpers.

On 2026-12-20 we compared canonical 0b11dea with the independent repair
at f9d95f1. Regression tests reproduced duplicate tracking variants,
temporary query fields in exports and inconsistent checkpoint checks.
The canonical subset passed all 100 tool tests with DuckDB Python 1.3.0
and 1.5.6, including a native CLI 1.5.6 comparison. The repair branch
passed 158 tool tests. These checks used local Parquet fixtures. They
measure selection and recovery, not public search coverage.

## Android Web search provider (MVP)

The Android Web tab uses the configured Mobster HTTPS search endpoint for native indexed listings. Mwmbl is disabled by default and excluded from release builds. Explicitly enabling `MOBSTER_ALLOW_EXPERIMENTAL_MWMBL=true` in a debug build permits first-page Mwmbl results, separately attributed and deduplicated by URL. Web suggestions use only the configured Mobster endpoint. When the index is absent, unavailable, or returns no pages, the user can explicitly open a DuckDuckGo results page in Mobster Browser. This is external browser navigation, not an API integration, crawler, or native Mobster listing. No external browser search query is sent without the user's action.

- API: `GET https://api.mwmbl.org/api/v2/search/?q={query}`
- Anonymous access requires no key; the current published anonymous allowance is 1,000 requests/month at 1 request/second per IP. Limits and availability are controlled by Mwmbl.
- The documented v2 search endpoint currently exposes no page parameter, so the anonymous integration returns its first result set only. "Load more" is available only when the configured Mobster node reports additional local pages.
- Search queries are sent directly from the Android device to Mwmbl when this provider is used. Do not treat this as a private, Mobster-hosted search service.
- **Licensing restriction:** Mwmbl states that search results are made available under CC BY-NC-SA 4.0. This is a non-commercial licence with ShareAlike obligations. Do not assume these results can be redistributed or used in a commercial Mobster release. Obtain appropriate permission or replace the provider before commercial use.
- This is an external search-provider integration, not proof of complete Internet coverage. Mwmbl's crawl/index coverage is independent and incomplete; Mobster's own crawler and index remain separate.

References: [Mwmbl API](https://api.mwmbl.org/api/v2/docs), [Mwmbl developer pricing and limits](https://developer.mwmbl.org/), [Mwmbl API terms](https://developer.mwmbl.org/terms/).


## Local node CLI

- `init [data-dir]` creates the local index and persistent node identity.
- `peer-advertise <https-base-url> [data-dir] [operator-label] [ttl-seconds]` prints a signed public advertisement (default TTL: seven days).
- `peer-import <advertisement.json> [data-dir]` imports an advertisement as an untrusted candidate. `peer-sync <https-directory-url> [data-dir]` fetches bounded directory snapshot pages and independently verifies each advertisement before registering it as a candidate.
- `peer-approve <node-id> [data-dir]` explicitly approves a candidate for federation.
- `peer-list [data-dir]` and `peer-revoke <node-id> [data-dir]` inspect and revoke trust.
- `mobster-directory [data-dir] [127.0.0.1:8788]` runs the separate SQLite-backed seed directory API (`GET`/`POST /v1/directory/peers`, signed-owner `DELETE /v1/directory/peers/{node_id}`, and `/healthz`). It binds to loopback only; public use requires a TLS reverse proxy with IP/network-level rate limits and operational abuse controls.

The peer-advertise command does not make a node publicly reachable. The service still binds to loopback only; a public HTTPS endpoint and independent operational/security review are prerequisites.

## Common Crawl seed bootstrap (experimental)

Mobster can turn Common Crawl's public host-index data into a bounded list of crawl candidates. The exporter uses DuckDB to query the published Parquet host index over HTTPS and emits the CSV format already accepted by `common-crawl-hosts`.

This is **seed discovery, not search-result ingestion**. It does not import Common Crawl page contents, create a global index, or make Mobster globally searchable. Mobster still has to fetch each candidate itself, obey robots.txt, archive pages and index them.

The upstream host-index project currently documents its v2 dataset as testing/experimental and estimates roughly 7 GB per crawl. Expect substantial bandwidth, CPU and temporary storage use; this is not a lightweight Android task. Use one crawl partition and a bounded host limit. The host-index schema and paths may change.

Requirements: Python 3 and DuckDB 1.4+.

```sh
python -m pip install "duckdb>=1.4"
python search-engine/tools/common_crawl_host_seeds.py --download-manifest --limit 10000 --output common-crawl-hosts.csv

# Import the resulting host list into the local crawler frontier:
cargo run --release --manifest-path search-engine/node/Cargo.toml -- \
  common-crawl-hosts common-crawl-hosts.csv ./mobster-search-data

# Start the frontier worker using the first exported host as its recurring anchor:
HOST="$(sed -n '2s/,.*//p' common-crawl-hosts.csv)"
cargo run --release --manifest-path search-engine/node/Cargo.toml -- \
  crawl-daemon "https://${HOST}/" ./mobster-search-data
```

The crawler's URL safety checks still validate every imported host before it enters the frontier. The seed import command does not download WARC files.

To turn a small, bounded subset of those hosts into actual Common Crawl page records, query the official CDXJ index and then feed the generated manifest into Mobster's resumable WARC importer:

```sh
# Queries are serial and rate-limited; defaults are 50 hosts and 1.2 seconds between requests.
python search-engine/tools/common_crawl_cdx_manifest.py \
  --seeds common-crawl-hosts.csv --max-hosts 50 --records-per-host 50 \
  --output common-crawl-records.csv

# Import at most 1,000 WARC records per run; repeat the same command until complete=true is reported.
cargo run --release --manifest-path search-engine/node/Cargo.toml -- \
  common-crawl-import common-crawl-records.csv ./mobster-search-data 1000
```

The CDX API is heavily rate-limited: do not parallelize requests or lower the delay. The generated CSV contains archive references, not page contents. The importer downloads bounded WARC byte ranges, validates the record and archive path, resumes from its checkpoint, and reconciles the WARC archive into Tantivy.

Upstream data and implementation references:
- [Common Crawl host-index project](https://github.com/commoncrawl/cc-host-index)
- [Common Crawl URL Index documentation](https://commoncrawl.org/url-index)
- [Common Crawl CDXJ Index documentation](https://commoncrawl.org/cdxj-index)

## Contributor onboarding

- [Local node operator quick start and safety limits](CONTRIBUTOR_GUIDE.md)

## Read next

- [Architecture and feasibility gates](ARCHITECTURE.md)

## Repeatable node regressions

Run `cargo test --all-targets --jobs 3` in `search-engine/node`.
On 2026-12-20 the isolated run 32 exposed a flaky rejection test. The
fixture could leave an existing prefix unchanged. The advertisement
test had the same issue. The tests now assert a changed fixture before
checking the expected rejection. Production verification is unchanged.
Locally all 254 tests passed and both cases passed 100 repetitions each.

## Offline publisher discovery

The local discovery cycle uses approved, exact origins. A plain sitemap
can supply up to 64 weak watch links after a successful robots check.
An ordinary location is only a lead. Explicit video declarations stay
on the existing stricter path, including when the same URL also occurs
in an ordinary map. Without the optional callback, sitemap callers get
no new fallback requests.

Each publisher group gets eight weak slots per cycle shared across
sources, with at most four observed links. Tracking aliases are folded
before counting observations and direct hints. Session fields do not
belong in review. Explicit native seed jobs retain their current retry
schedule. Publication still requires independent validation.

On 2026-12-20 the isolated change on 2c44c34 passed 118 crawler and
888 backend tests on disposable PostgreSQL. The 43 focused tests are
included in those counts. This tests scheduling, persistence and parsing.
It establishes no live coverage or serving readiness.
