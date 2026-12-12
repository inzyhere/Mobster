# Mobster Search Node — local crawler and federation foundations

This crate contains a local Tantivy search API, a bounded robots-aware network crawler, and trusted-peer result-ranking utilities. The crawler can seed a URL, discover bounded HTML links and public sitemap/RSS/Atom entries, archive responses in WARC and replay them into a local index. The index distinguishes video-bearing pages from ordinary web pages using public HTML metadata; it stores the source page URL, not expiring media stream URLs. Federation source includes operator-pinned trusted peers, signed identity challenge-response, signed search requests and responses, DNS-pinned HTTPS transport, bounded concurrent fan-out to up to eight peers, and reciprocal-rank fusion. It remains experimental and loopback-only; no public peer discovery or shard replication is deployed.

## Requirements

- Rust 1.85 or newer (edition 2024; the crate declares `rust-version = "1.85"`).
- No external API keys, paid services, Render, or cloud account.
- Data directory is local and explicit.

## Build

```sh
cd search-engine/node
cargo test
cargo build --release
```

## Run

```sh
# Initialize the local index
cargo run -- init ./data

# Queue multiple public seed URLs from a newline-delimited text file
cargo run -- seed-file ./public-seeds.txt ./data

# Seed one URL and crawl it
cargo run -- crawl-once https://example.org/ ./data

# Crawl a bounded number of queued pages, discovering links
cargo run -- crawl-run https://example.org/ 50 ./data

# Run a continuous polite crawler until Ctrl+C
cargo run -- crawl-daemon https://example.org/ ./data

# Replay an existing archive, rebuild a schema-incompatible index safely, or run the loopback-only API
cargo run -- ingest-warc ./data/crawl.warc.gz ./data
cargo run -- rebuild-index ./data
cargo run -- serve ./data 127.0.0.1:8787
```

`crawl-run` accepts a maximum of 1 to 1,000 pages. It waits up to 60 seconds for delayed queue work, then exits. Re-run it to continue processing the persistent frontier. A seed site's `robots.txt` Sitemap directives are added to the frontier; sitemap indexes and RSS/Atom feeds can enqueue further public page URLs.

## Seed corpus format

JSONL ingestion remains available for deterministic development:

```json
{"url":"https://example.org/watch/one","title":"Example video page","description":"Video description.","body":"Searchable page text.","content_type":"video","fetched_at":1796601600}
```

The optional `description` is indexed alongside `body`, so description-only records remain searchable. `content_type` accepts `web` or `video` and defaults to `web`. JSONL/web ingestion computes a SHA-256 fingerprint from the trimmed title, content type, and searchable text; exact duplicates across different URLs collapse to one result, with the last ingested copy retained. WARC video records use a separate fingerprint that also includes the canonical source-page URL and available thumbnail, duration and publication date, so clips sharing a title and description are not collapsed merely because their searchable text matches. Replaying a page first removes its previous source-URL results, then writes the current set of video records. Near-duplicates remain as indexed documents but are clustered at query time: the highest-ranked web page is retained as the representative and up to 10 distinct alternate publisher URLs are exposed in `alternate_sources`. Exact SHA-256 content fingerprints are compared first, followed by full-page SimHash and a conservative legacy preview-overlap fallback. Video results are excluded from this web-page clustering. WARC replay classifies pages as `video` when public Open Graph/Twitter video metadata, a video/source element, a recognized embed iframe, or a valid JSON-LD `VideoObject` with source/thumbnail metadata is present. JSON-LD detection parses actual `application/ld+json` script blocks (including arrays and `@graph`) rather than matching arbitrary page text; malformed JSON and unrelated script types are ignored. For classified pages, replay extracts up to 20 distinct source-bearing JSON-LD `VideoObject` entries per page and indexes each as a separate result sharing the source page URL. It prefers each video's title (`name`/`headline`) and extracts its description, thumbnail URL, duration and upload/publication date. Missing fields on each JSON-LD video are supplemented from page-level Open Graph/Twitter metadata without overwriting video-specific values. If no source-bearing JSON-LD video objects are available, one page-level result is built from Open Graph/Twitter metadata, falling back to up to 20 native HTML `<video poster>` entries when present. Native poster URLs are resolved against the source page (including root-relative and protocol-relative paths) and retained only after public-URL validation; `<video src>` and `<source src>` media URLs are never stored. These fields are returned by the search API. Only validated public thumbnail URLs are retained; contentUrl/embedUrl media sources and signed stream URLs are deliberately not persisted. Metadata is best-effort and may be absent. This is metadata-based discovery, not proof that playback works. Video Sitemap XML (`application/xml` or `text/xml`) is also recognized: up to 20 `<video:video>` entries are extracted per archived sitemap, each indexed against its validated public page `<loc>` with title, description, safe thumbnail, duration and publication date. Media/player locations are deliberately ignored. XML sitemap documents without video entries are not indexed as ordinary web pages.

## Search API

- `GET /healthz`
- `GET /status` (local index/frontier counters, archive modification time, estimated unindexed archive bytes and checkpoint consistency)
- `GET /v1/search?q=example&page=0&limit=10`
- `GET /v1/search?q=travel&kind=video` (video-bearing pages only)

The API binds only to loopback. Public binding remains disabled until authentication, TLS termination and abuse controls exist.

## Local index-lock contention measurement

A standard-library Python harness is available at `scripts/index_lock_contention.py`. It creates a temporary, isolated index, starts the loopback API, sends concurrent search requests, and runs JSONL ingestion in separate processes so shared search locks contend with the exclusive maintenance lock. It captures `search`, `status`, and `exclusive_maintenance` wait/hold samples and reports p50/p95/p99 microseconds.

Build the node first, then run:

```sh
python3 scripts/index_lock_contention.py \
  --binary ./target/release/mobster-search \
  --fixture ./path/to/representative-corpus.jsonl \
  --query video \
  --searchers 4 \
  --duration 30 \
  --maintenance-runs 3
```

The harness uses only localhost and a temporary data directory; it does not open or modify the normal Mobster data directory. The fixture should contain enough representative records for the expected index size and the query should match those records. A tiny fixture is useful only as a smoke measurement, not as a production sizing signal. This is a synthetic local workload, not a production benchmark. Compare several corpus sizes and repeated runs before considering a lock redesign. The harness has been added to source but has not been executed in this environment.

## Implemented crawler behavior

- Durable SQLite frontier with URL deduplication, a global one-million-record cap, per-host active-queue caps, depth limit 32, atomic leases, expired-lease recovery, retries and failure states. Successful-fetch timestamps are persisted and used by the seven-day recrawl schedule. ETag and Last-Modified validators are persisted per URL and sent with conditional requests on recrawl; HTTP 304 responses refresh freshness without downloading or re-indexing the page body.
- One active lease per origin. Default delay is at least one second; supported robots Crawl-delay values are persisted across restarts.
- Each HTTP request resolves DNS once, rejects any non-public answer, pins the accepted addresses into a no-proxy Rustls HTTP/1 client, and applies bounded DNS, connect, request, header and body limits.
- Redirects are manual and limited to five hops. Every destination is revalidated, DNS-pinned and checked against that origin's robots policy. HTTPS-to-HTTP downgrade is blocked.
- Robots responses are cached for 24 hours. The bounded parser supports MobsterBot-specific user-agent groups, Allow/Disallow, longest-match precedence, wildcard and terminal-anchor patterns, and Crawl-delay. This is a practical subset, not a claim of full RFC 9309 conformance.
- Network failures, invalid robots data, 429 and 5xx defer crawling. Numeric and HTTP-date Retry-After values are honored up to one hour; otherwise bounded exponential backoff is used.
- HTML anchor discovery is capped at 1,000 links per page. Unsafe schemes/private IPs, duplicate URLs, anchor rel=nofollow, robots nofollow and URLs beyond depth 32 are excluded.
- X-Robots-Tag and HTML robots/MobsterBot noindex directives are respected during WARC replay. Noindex pages remain archived but are omitted from the search index.
- Responses are appended to the locked WARC archive before frontier jobs are completed. Successful text/html and text/plain identity-encoded responses are replayed into Tantivy.
- WARC append and replay both validate the archive and truncate an incomplete or corrupt tail before proceeding. Regression tests cover restart recovery when a process is interrupted during a gzip-member append.

## Remaining limitations

- The index schema stores both the indexed canonical URL and the original fetched `source_url`. This lets WARC replay remove every prior document from a fetched page even when its publisher changes the canonical URL or a later response becomes noindex/non-success. The schema also includes a SHA-256 content fingerprint. Existing indexes created before the `source_url` field was added are intentionally rejected as schema-incompatible. Run `cargo run -- rebuild-index ./data` to replay `./data/crawl.warc.gz` into a separate staging index; only after replay commits does the command swap it into place and retain the old index as `index.backup-<timestamp>`. A failed replay leaves the active index untouched. If `index.rebuild` already exists, the command refuses to overwrite it; inspect or move that directory manually first. JSONL-only records are not recoverable from WARC, so preserve and separately re-ingest any JSONL source files that are part of your corpus.
- `seed-file` accepts up to 10,000 newline-delimited public HTTP(S) URLs, ignores comments/blank lines, rejects unsafe targets, and queues each unique seed once. The seed list is operator-supplied; this is not an automatic global website directory.
- `crawl-daemon` is a continuous, single-worker CLI process that processes up to 50 pages per indexing batch, requeues pages older than seven days on an hourly check, and stops after the current request when Ctrl+C is received. It is not installed as an OS service and still requires an operator to keep the process running. The daemon indexes only newly appended WARC gzip members using an atomically replaced byte-offset checkpoint (`crawl.warc.offset`); if the archive is truncated behind that checkpoint, it safely falls back to a full replay. The crawler is sequential, not a distributed worker pool. Discovered URLs have fragments and common analytics parameters removed while functional query parameters are preserved. During WARC replay, a safe publisher-declared HTML `rel=canonical` URL is resolved against the fetched page and used as the indexed URL; malformed or unsafe declarations fall back to the fetched URL. This does not verify that the canonical target exists or choose the best source when publishers disagree. Sitemap/RSS/Atom ingestion is basic and bounded. `crawl-run` requeues successfully completed pages after seven days, capped by that invocation's `max-pages`; this is a fixed interval, not adaptive freshness scheduling. Numeric and HTTP-date Retry-After values are honored, bounded to one hour. Conditional ETag/Last-Modified recrawls use HTTP 304 to avoid retransferring unchanged content; a crawler admin API is not implemented.
- HTML extraction is lightweight, not a standards-compliant HTML5 parser. Video classification only sees metadata exposed in fetched HTML; JavaScript-rendered pages, private/login-gated social content, DRM and full platform feeds are not discovered by this crawler.
- Compressed HTTP entity bodies are rejected. There is no global worker concurrency semaphore or production crawl observability.
- SQLite link enqueue and WARC append are not one atomic transaction. Full power-loss durability and directory-entry durability have not been established.
- Federation query transport is implemented in source: an operator-pinned HTTPS peer registry, signed identity challenge-response, signed request/response payloads, DNS-pinned HTTPS connections, bounded fan-out to up to eight peers, and reciprocal-rank fusion. It is not publicly reachable or production-qualified. Signed shard transfer, replicated indexes, automatic peer discovery and distributed crawl coordination are not implemented. V1 peer responses omit alternate-source metadata to preserve compatibility with older signed-payload verifiers.
- The Rust source has not been compiled or tested in this environment. No live crawl has been verified. Run `cargo test` and `cargo build --release` in a Rust 1.85+ environment, then exercise the crawler against a controlled test site before integrating it into Mobster.


**Important:** This is still an isolated, loopback-only search-node prototype. It is not connected to Mobster's Android feed, does not provide a public global index, and has not been compiled or live-tested. A global index needs independently operated, always-on nodes with real storage and bandwidth; the zero-cost requirement does not make those resources appear automatically.
