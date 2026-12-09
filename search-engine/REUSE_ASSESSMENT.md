# Mobster Search: Open-Source Reuse Assessment

**Branch:** `feature/mobster-discovery-feed`  
**Assessment date:** 2026-12-09  
**Decision:** reuse-first; preserve Mobster's API and safety boundaries. First adopted upstream component: Mozilla Public Suffix List support via the MIT-licensed `psl` crate.

This assessment is a source-selection checkpoint, not a claim that any candidate has been integrated or tested.

## What Mobster already has

The current Rust node already contains a Tantivy index, WARC archive/replay, SQLite crawl frontier, DNS-pinned HTTP fetcher, robots policy, redirect validation, URL/SSRF checks, a loopback search API, and signed peer-search federation. Replacing the entire node with another project would discard working Mobster-specific behavior and create a large compatibility migration.

The target is therefore **selective reuse of proven components**, not an unconditional repository transplant.

## Candidate comparison

| Project | Relevant capability | License | Fit and decision |
|---|---|---|---|
| [mycel](https://github.com/splch/mycel) | Complete Rust crawler, WARC store, Tantivy index, SQLite state, ranking, Common Crawl bootstrap, peer federation and WARC shard sync | AGPL-3.0-only | Closest architectural match. Strong reference for design, but source reuse has AGPL obligations. Its API, database schema, node identity and wire protocol are not drop-in compatible. |
| [Spider](https://github.com/spider-rs/spider) | Rust crawler library; streaming pages, concurrency, crawl depth/delay and robots support | MIT | Best permissively licensed crawler candidate. Evaluate as a crawler adapter, not as a replacement for Mobster's frontier, archive or index. Must prove that its fetch path can preserve Mobster's DNS pinning, private-address/SSRF protections, redirect policy, per-origin politeness and bounded resource limits before production use. |
| [YaCy](https://github.com/yacy/yacy_search_server) | Complete peer-to-peer web search engine and crawler | GPL-2.0-or-later with some LGPL components | Functionally relevant but Java-based and a substantial architecture/API mismatch. Keep as a behavior and operations reference; not the first integration target. |
| [SearXNG](https://github.com/searxng/searxng) | Metasearch aggregation across upstream search services | AGPL-3.0 | Not a fit for Mobster's independent web index requirement. It aggregates external engines and must not be represented as Mobster's own crawler/index. |
| [Apache Nutch](https://nutch.apache.org/) | Mature extensible web crawler and indexing ecosystem | Apache-2.0 | Permissive, but Java plus Hadoop/Solr-oriented integration adds substantial runtime and operational complexity compared with the existing Rust node. |

## Source-level findings: Mycel

Inspected upstream `splch/mycel` main at commit `07a671d03c4fbb68f459d24af262a3dec563c913`, including `src/bootstrap.rs`, `src/rank.rs`, `Cargo.toml`, and its license.

### Common Crawl bootstrap

- Mycel keeps dataset selection outside its Rust binary. DuckDB, Athena, or the Common Crawl CDX API produce two manifests: `hosts.csv` with host-level `hcrank10`, and `records.csv` with URL plus WARC filename, byte offset, and record length.
- It seeds host centrality first, then issues HTTP byte-range requests to `data.commoncrawl.org`, appends the returned WARC members to its own archive, and routes them through its ordinary extraction/indexing pipeline.
- It checkpoints progress in chunks and records failed URLs separately. This is a practical bootstrap pattern: import a selected corpus first, then let Mobster's own crawler expand and refresh it.
- The public host-index recipe is explicitly described upstream as a **testing** dataset and its schema can change. It must not become a hard dependency or be presented as a stable production feed.
- **Do not copy Mycel's fetch implementation into Mobster.** Its bootstrap creates a separate ordinary `reqwest::Client`; Mobster's fetch boundary is DNS-pinned and enforces its own URL/SSRF policy. The imported WARC path also needs explicit byte-range length, response-header, maximum-record-size, and archive-integrity checks before data is accepted. A trusted dataset pointer does not remove the need to validate every downloaded record.
- Mobster already has a bounded WARC response archive and replay path, but the crawl frontier currently does not persist a durable host-to-host link graph or external centrality seed. Therefore, Common Crawl import is not just a downloader: it needs a deliberate adapter into Mobster's existing archive, metadata/indexing, and frontier models.
- A bounded `common-crawl-hosts <hosts.csv> [data-dir]` command now imports the first CSV column as HTTPS crawl seeds (also accepting explicit HTTP(S) URLs). It caps input at 10,000 rows, bounds row size, handles quoted first-column values, and routes every seed through Mobster's existing URL/SSRF validation before enqueueing. This is **host-seed ingestion only**: it does not fetch Common Crawl WARC byte ranges, trust external offsets, import host scores, or create an instant populated index. The normal Mobster crawler still fetches accepted seeds through its DNS-pinned fetcher. A separate `fetch_common_crawl_warc_range` transport primitive accepts only bounded `crawl-data/.../*.warc.gz` paths, pins DNS for the fixed `data.commoncrawl.org` origin, disables redirects, requests an exact HTTP byte range, requires a matching `206`/`Content-Range`, and caps each response at 12 MiB. `archive::append_common_crawl_warc_gzip_member` now independently decompresses one bounded gzip member, validates WARC 1.0/1.1 response framing and embedded HTTP headers, rejects unsafe target URLs and unsupported transfer encodings, then re-archives the response in Mobster's native WARC format. Regression tests cover a valid import, non-response records and a private-address target. The bounded `common-crawl-import <records.csv> [data-dir] [max-records]` CLI now parses four-column rows, validates URL/path/range fields, fetches byte ranges through the DNS-pinned Common Crawl transport, validates and rearchives each WARC response, and stores a SHA-256-manifest-keyed SQLite line checkpoint. The default batch is 100 records and the hard per-run cap is 1,000. Fetch/archive failures leave the failing row pending for retry. Each native WARC record carries a deterministic `WARC-Mobster-Import-Key` derived from the manifest SHA-256 and CSV line number. The importer checks that key under the archive sidecar lock before appending, so a retry after a crash between archive sync and SQLite checkpoint commit recognizes the already-written record instead of duplicating it. This is crash-retry idempotency for a valid, recoverable archive; it is not a distributed transaction across the archive and SQLite, and archive corruption/recovery outside the valid-member boundary still requires operator attention. Duplicate rows are counted in the report's `skipped` total. The CLI now runs incremental WARC-to-Tantivy reconciliation after every importer invocation, including duplicate-only retries and already-completed manifests; this closes the separate crash window where the archive append succeeded but the import checkpoint or search-index replay did not. The indexer's own durable replay checkpoint makes this reconciliation a no-op when already current. The replay checkpoint now stores the archive length and a SHA-256 fingerprint of the 64 KiB window immediately preceding its byte offset. On startup, Mobster verifies that checkpoint against the current archive; truncation, replacement, or changed bytes before the saved offset forces replay from byte zero. Legacy offset-only checkpoints are treated as unverifiable and trigger one full replay.  Checkpoint publication now writes and `sync_all`s the temporary file, atomically renames it, then syncs the containing directory, reducing the chance that a power loss loses a completed checkpoint rename. This detects ordinary replacement/truncation without hashing the entire archive on every run; as with any bounded fingerprint, a deliberately constructed replacement preserving the checked window is not cryptographically ruled out. The replay checkpoint is now also bound to a unique generation marker stored inside the active Tantivy index. Creating a new index (including after deletion or loss of its metadata) creates a new generation ID; a checkpoint from another generation forces replay from byte zero. Older structured checkpoints without a generation ID are treated as stale and safely replayed. Existing Tantivy indexes are also required to construct a reader before Mobster accepts them; if reader construction fails, Mobster refuses normal open/ingest and directs the operator to preserve the damaged files and run the explicit WARC-backed `rebuild-index` flow. This is an early structural check, not a full checksum of every segment or a guarantee against corruption discovered only during later queries. The manifest is capped at 64 MiB. Each successful batch is replayed into the existing Tantivy index using Mobster's incremental WARC checkpoint. This is not a public corpus or production bootstrap deployment.

### Host-graph ranking

- Mycel computes harmonic centrality from a persisted directed host-link graph. It uses exact breadth-first traversal for smaller graphs and a HyperBall/HyperLogLog approximation above a configured host threshold, then percentile-normalizes scores.
- It uses Common Crawl's host score only as a bootstrap seed; its own observed webgraph can later replace that estimate.
- Mobster previously had URL discovery and crawl scheduling but no durable host-link graph. The current implementation now records directed cross-host edges from accepted HTML hyperlinks in the existing SQLite frontier database. It excludes self-links, respects the existing link-level and response-level nofollow filters, deduplicates edges, tracks first/last observation and a bounded observation count, and caps storage at two million edges and 500 destinations per page.
- Sitemap and feed discoveries still enter the crawl frontier but are deliberately excluded from the hyperlink graph; they are not equivalent to observed page-to-page links.
- A separate `host_rank` module now provides an independently authored, deterministic sampled harmonic-centrality calculation. It rejects snapshots above 100,000 edges or 10,000 distinct hosts, samples at most 128 evenly spaced source hosts, and bounds traversal depth at six. Unit tests cover directed reachability, determinism, invalid/self edges, empty graphs, and oversized input.
- The calculation reads a deterministic SQLite snapshot through `Frontier::host_link_snapshot`; snapshots above 100,000 edges are rejected rather than silently truncated. `host_rank::score_and_persist_frontier` now calculates and atomically replaces a versioned score snapshot in `host_centrality_scores`, retaining algorithm version, computation time, graph edge count and source sample count. `Frontier::top_host_centrality_scores` reads the highest scores with a bounded limit. Tests cover deterministic snapshots, persisted graph scoring, score replacement and ordering. Search ranking now reads up to 1,000 highest persisted publisher scores from the local frontier database, ignores scores older than seven days or from unknown algorithm versions, folds subdomains into registrable publishers, and applies a capped +3% multiplier after BM25, freshness and title relevance. If the frontier or score data is unavailable, search falls back to the existing text-based ranking. The authority signal is local-only and is not included in federated peer ranking. Scores are not yet exposed through a public API or seeded from Common Crawl. Existing databases acquire the new table automatically on open; no destructive migration is intended. The `rank-hosts [data-dir]` CLI command explicitly recomputes and persists the score snapshot. The continuous `crawl-daemon` also performs an initial refresh and then attempts a refresh every six hours; an oversized graph retains the previous snapshot, and a refresh error is logged without stopping crawling. This is best-effort scheduling inside the daemon, not a separate scheduler or a guarantee that scores are always fresh.
- Treat external host ranks as a bounded prior, not as unquestioned truth. Preserve a separate source/provenance field and avoid silently mixing external scores with Mobster-measured graph scores.

### License and adoption decision

Mycel declares **AGPL-3.0-only** in its package manifest. AGPL section 13 includes a source-offer requirement for modified network-interactive versions. Do not copy or adapt its bootstrap or rank source into Mobster without first deciding that the project can meet the applicable AGPL obligations. The current work reuses its architecture as a reference only; no Mycel source has been copied.

## Initial technical decisions

1. **Do not replace the current node wholesale.** Its Mobster-specific URL safety, WARC replay, index API and signed peer protocol are valuable and already implemented.
2. **Reuse Spider's small `psl` dependency, not its crawler fetch path.** Mobster groups result hosts by registrable publisher domain using Mozilla's Public Suffix List. This fixes subdomain-based diversity loopholes (for example, `www.example.co.uk` and `blog.example.co.uk`) without changing result scoring or stored index schema. The crate is MIT licensed and is the same PSL dependency used by Spider. Spider's crawler itself remains unadopted: its own HTTP client/DNS behavior must not bypass Mobster's pinned fetcher and URL safety boundary.
3. **Use Mycel as a design reference, not a source donor for now.** The Common Crawl manifest workflow and host-graph ranking are worth adapting independently, but direct source reuse is blocked pending an explicit AGPL decision and a security-compatible Mobster importer.
4. **Keep Mobster's public API stable.** Any adopted component must sit behind the existing Mobster API or a versioned adapter. Android should not become coupled to an upstream project's private data model.
5. **Retain security controls even if an upstream library has similar features.** Verify SSRF/DNS rebinding, redirect downgrade, robots semantics, decompression/body limits, archive integrity, peer authentication and resource quotas at the integration boundary.
6. **No fake completeness.** A crawler library is not a populated global index; a metasearch adapter is not an independent index; federation code is not a live volunteer network.

## Integration gates

Before adopting any further source or dependency:

- Verify the exact upstream commit, release, license and transitive licenses.
- Identify the precise modules and behaviors to replace; document what remains Mobster-owned.
- Confirm Android/server API compatibility and Rust toolchain/dependency compatibility.
- Preserve existing data or provide an explicit, reversible migration path.
- Keep upstream attribution and required license notices.
- Do not claim a successful integration until the source is reviewed and the relevant build/runtime behavior is actually verified.

## Upstream references

- [Mycel source tree at inspected commit](https://github.com/splch/mycel/tree/07a671d03c4fbb68f459d24af262a3dec563c913)
- [Mycel bootstrap implementation](https://github.com/splch/mycel/blob/07a671d03c4fbb68f459d24af262a3dec563c913/src/bootstrap.rs)
- [Mycel host-graph ranking implementation](https://github.com/splch/mycel/blob/07a671d03c4fbb68f459d24af262a3dec563c913/src/rank.rs)
- [Mycel license](https://github.com/splch/mycel/blob/07a671d03c4fbb68f459d24af262a3dec563c913/LICENSE)
- [Spider README and MIT license](https://github.com/spider-rs/spider)
- [YaCy repository and license notes](https://github.com/yacy/yacy_search_server)
- [SearXNG repository and license](https://github.com/searxng/searxng)
- [Apache Nutch](https://nutch.apache.org/)
