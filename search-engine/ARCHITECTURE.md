# Mobster Search Engine — Architecture Decision Record

**Current implementation checkpoint (2026-12-08):** The Rust node source includes a local Tantivy full-text index, JSONL ingestion, a loopback-only HTTP search API, bounded blocking query workers, gzip-member WARC archive/recovery, and a SQLite frontier. The crawler uses DNS-pinned no-proxy HTTP requests, per-origin robots checks, bounded redirects, HTML link discovery, sitemap/RSS/Atom URL discovery, nofollow/noindex handling, conditional recrawls, and seven-day freshness scheduling. A continuous single-worker `crawl-daemon` command now processes bounded batches until Ctrl+C; an operator-supplied `seed-file` can enqueue up to 10,000 public URLs. The daemon uses member-boundary WARC offsets and an atomic checkpoint to index only newly appended records instead of replaying the entire archive on every batch. WARC replay extracts public HTML video metadata, multiple JSON-LD VideoObjects, safe thumbnails, and tracks fetched `source_url` separately from canonical URLs to replace stale records. It also recognizes Google Video Sitemap XML and indexes up to 20 validated page URLs with their publisher-declared video metadata while discarding media/player locations. A WARC-backed `rebuild-index` command builds in staging and preserves the previous index as a backup. The loopback API exposes `/status` counters for index documents, frontier states, archive modification time, estimated unindexed archive bytes, and checkpoint consistency. Local search now applies bounded host diversity after BM25/title-boost ranking and before pagination. Trusted-peer registry validation and reciprocal-rank fusion exist as standalone utilities only. These changes are source-only: they have not been compiled or executed in this environment and have not been tested against a live site. No authenticated peer transport, shard replication, peer discovery, public API, Mobster backend/Android integration, or multi-node network exists. The engine is still a local prototype, not a universal global index. See [node README](node/README.md), [API contract](API.md), and [crawler safety design](CRAWLER.md).

**Status:** Proposed; must pass feasibility gates before production integration  
**Date:** 2026-12-07  
**Scope:** Search infrastructure only. No changes to Mobster's Android search UI or existing backend in this phase.

## 1. Product requirements

The search engine must be built for Mobster users, not for implementation convenience.

Hard constraints:

1. ₹0 operating spend. No paid API, paid hosting, paid storage, card-based trial, or hidden billing.
2. No Render service, Render instance-hour consumption, or Render storage dependency.
3. Search must not consume Mobster app users' phone CPU, battery, mobile data, or storage for crawling/indexing.
4. Search outages must not affect video feeds, playback, downloads, authentication, or other Mobster features.
5. One stable API contract for Mobster. The contract may be served by multiple independently operated nodes.
6. No fake search results, no scraping Google/Bing result pages, and no provider dependency disguised as our own index.
7. No production integration until coverage, relevance, latency, availability, security, and storage behavior pass explicit tests.

## 2. Hard feasibility boundary

Zero-cost software does not create compute, bandwidth, public network reachability, or disk capacity. A distributed design can spread those resource requirements across independently operated volunteer nodes; it cannot guarantee that enough volunteers exist or stay online.

Therefore:
- The total index can grow by adding nodes, but every node still has finite storage.
- Search availability depends on the number and geographic/network diversity of healthy nodes.
- If the network has too few healthy nodes, we must not claim Google-like coverage or reliability.
- The app must not be integrated until the network passes the acceptance gates in §9.

These are engineering facts, not optional caveats.

## 3. Architecture direction: federated full-stack nodes

Use a federation of complete search nodes, not a single central index and not a keyword-sharded DHT.

Each node contains:
- A polite crawler with robots.txt enforcement, per-host politeness, timeouts, and crawl budgets.
- A durable, append-only document archive (WARC or an equivalently documented open format).
- A rebuildable full-text index.
- Local ranking and result-snippet generation.
- A versioned HTTP search API.
- A node identity and an explicit allowlist of trusted peers.

Federation:
- Nodes exchange immutable, integrity-checked document shards only with trusted peers.
- Nodes can query trusted peers in parallel under strict deadlines.
- Results are deduplicated by canonical URL.
- Scores from different nodes are not assumed comparable; merge by rank fusion (e.g. reciprocal-rank fusion) and then apply global host diversity.
- Dead or slow peers are skipped through health tracking and circuit breakers.
- No peer may inject arbitrary crawl jobs or index content without validation.

A single API contract does not mean one central server. Each node implements the same contract; the client-side coordinator or a thin stateless query coordinator can fan out to currently healthy peers. The final topology must avoid a single always-on Mobster-owned gateway.

## 4. Data and storage model

- Raw crawled documents are the source of truth.
- Search indexes are derived and rebuildable.
- Each node stores only the crawl corpus it contributes and the shards it explicitly chooses to replicate.
- Shards are immutable, content-hashed, resumable, and quota-controlled.
- Index growth is bounded per node by operator-configured budgets; nodes can reject new shards rather than fill disks.
- The network's total capacity grows only when contributors add real storage and bandwidth.
- Common Crawl can be used as a free source of public crawl records for selective bootstrap. We must not attempt to mirror its entire archive. Processing, transfer, and local storage still consume real resources.
- Respect robots.txt, site crawl policies, noindex directives, and takedown/block requests.

## 5. Search API contract (initial proposal)

`GET /v1/search?q={query}&page={page}&limit={limit}&lang={language}`

Response fields:
- `query`, `page`, `has_more`
- `results[]`: `title`, `url`, `canonical_url`, `snippet`, `display_domain`, `favicon_url` (optional), `published_at` (optional), `language`, `source_node`
- `meta`: elapsed time, responding-node count, partial-results flag, index freshness timestamp

Rules:
- Only HTTP/HTTPS result URLs.
- Snippets must be extracted from indexed page content, not fabricated.
- Favicon and publication date are optional; missing metadata is omitted.
- Search errors are explicit and retryable. Partial results are labelled internally for diagnostics, not disguised as complete coverage.
- Query logs must not store raw personal queries by default.

## 6. Candidate implementation components

These are candidates, not final selections:
- Rust for the search node and query-serving path.
- Tantivy or another embedded full-text index with a verified permissive license.
- SQLite for crawl metadata/frontier, with explicit migration and recovery tests.
- WARC for durable source documents.
- QUIC-based peer communication or another reviewed transport with stable peer identity.
- BM25 plus measured link/host-authority and freshness signals.
- Reciprocal-rank fusion for cross-node result merging.

The Mycel project is a useful public design reference for complete federated nodes, WARC-backed storage, Tantivy indexing, and explicit peer lists. It is licensed AGPL-3.0 and is not being copied or vendored. Any reuse would require a separate license and dependency review. Reference: https://github.com/splch/mycel

Common Crawl provides free access to crawl archives, but those archives are data—not a ready-made full-text search API. Reference: https://commoncrawl.org/get-started

## 7. Security and abuse controls

- No open anonymous peer-to-peer crawl submission.
- Explicit peer identity and trust allowlists.
- Per-peer and per-query rate limits.
- Bounded request sizes, crawl depth, redirects, response bytes, and concurrency.
- SSRF protection: crawler cannot access private, loopback, link-local, or cloud metadata addresses.
- DNS rebinding and redirect targets must be revalidated.
- Robots.txt and noindex enforcement.
- HTML parsing must not execute scripts.
- Archive and index inputs must be treated as untrusted.
- Signed shard manifests, hashes, quotas, and resumable transfer.
- Search results must not be able to inject markup into Mobster's UI.

## 8. Isolation from Mobster

- Search engine is a standalone process and code package.
- No schema migrations to Mobster's production database.
- No new Mobster backend dependency.
- No Render configuration or deployment changes.
- Android integration happens only after the engine passes qualification.
- If every search node is unavailable, only the Web tab reports search unavailable; all other Mobster features remain unaffected.

## 9. Production qualification gates

Do not call the engine production-ready or integrate it into Mobster until all gates pass.

### Network and capacity
- At least 3 independently operated, geographically/network-diverse nodes for the initial production network.
- Demonstrated shard replication and recovery after a node disappears.
- Storage quotas and disk-full behavior tested.
- No single node or peer directory is a mandatory query dependency.

### Performance
- Provisional target: p95 search response under 1.5 seconds for warm queries at the agreed initial result count.
- p99 and cold-query latency measured and published.
- Search load test at 10x expected launch concurrency.
- Slow/dead peers must not hold the user-facing request beyond the hard deadline.

### Availability and correctness
- At least 99% successful query completion during a continuous 7-day soak with partial peer failures injected.
- No crash, unbounded memory growth, unbounded disk growth, or corrupted index during soak.
- Search quality measured against a fixed human-judged query set, including English and Hindi, India-specific navigational queries, international queries, and long-tail queries.
- No production launch if relevance is materially worse than the agreed baseline.

### Compliance and safety
- Robots/noindex tests pass.
- SSRF, redirect, decompression-bomb, parser, and malicious-shard tests pass.
- License and dataset-use review completed.

Targets are gates to test, not claims that the current network meets them.

## 10. Phased implementation

1. **Feasibility spike:** validate build/runtime, storage footprint, WARC ingest, local search quality, and API latency on a small frozen corpus.
2. **Single-node engine:** crawler, archive, index, ranking, health, and API with deterministic tests.
3. **Federation:** peer identity, allowlists, query fan-out, result fusion, shard sync, quotas, and failure isolation.
4. **Community node onboarding:** opt-in desktop/server contributor package; no silent phone crawling or storage.
5. **Network qualification:** multi-node soak, query benchmark, coverage benchmark, and failure injection.
6. **Mobster integration:** only after all production gates pass.

## 11. Explicit non-goals

- No Google/Bing SERP scraping.
- No paid provider fallback.
- No Render.
- No crawling on Mobster users' phones.
- No automatic use of arbitrary public peers.
- No promise of unlimited storage or Google-scale coverage without measured contributor capacity.
- No changes to Mobster's existing video, download, authentication, or feed systems in this phase.
