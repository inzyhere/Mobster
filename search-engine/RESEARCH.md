# Search engine research — 2026-12-07

This note records the evidence used to choose Mobster's initial architecture. It is deliberately separate from implementation claims.

## Executive finding

The most promising zero-cost architecture to investigate is a federation of complete search nodes, each with its own crawler, durable archive, local full-text index, ranking, and the same HTTP API. It avoids one central index and avoids DHT-partitioned keyword lookups.

This is not yet a production solution. A useful network requires independent operators to contribute real always-on compute, bandwidth, public reachability, and storage. Without those contributors, there is no reliable global search service.

## Candidate findings

### Mycel — strongest architecture reference, not adopted as a dependency

Repository: https://github.com/splch/mycel

What is useful:
- One complete search engine per node.
- WARC is the durable source of truth; the Tantivy index is rebuildable.
- SQLite tracks crawl state and document metadata.
- BM25 plus local harmonic-centrality ranking.
- Explicit trusted peer lists; query fan-out and immutable WARC shard exchange.
- Common Crawl bootstrap support.
- No DHT or global mutable state.

Why not blindly adopt it:
- License is AGPL-3.0. We will not copy or vendor its code without an explicit licensing decision.
- The project is young (v0.4.0 release observed; the main repository metadata showed a small project with one open maintenance PR).
- An open PR created 2026-12-05 describes a 72.7 GB live database and status-count queries taking roughly 210 seconds on that operator's machine. The PR proposes moving expensive statistics off the request path. This is a useful warning that storage and operations still need careful design.
- The project's own benchmark document separates frozen-corpus ranking evaluation from live crawl coverage; a passing relevance benchmark is not proof of web-scale coverage.
- Federation is explicit-peer and trust-based. It does not create a volunteer network automatically.

Use its published design as research, not as copied implementation. Build our own code using individually license-reviewed dependencies.

### Mwmbl — useful community-crawling research, unsuitable as our current foundation

Repository: https://github.com/mwmbl/mwmbl

- Crawling is distributed across volunteer machines, but the searchable index is centralized.
- Its crawler extension sends crawl results to a central API and long-term object storage.
- Its own README says the index is much smaller than commercial search indexes.
- The central index and object-storage requirements conflict with our no-paid-hosting/no-paid-storage constraint unless a durable volunteer operator supplies those resources.
- Its AGPL license and search-result/content terms require a separate legal review before reuse.

### YaCy — not selected

- Its DHT/reverse-word-index model distributes index terms across peers.
- Search latency and completeness depend on peer availability and network topology.
- It has a long history, but its public network has not demonstrated the consistency required for Mobster's default consumer search experience.
- We should not adopt the public network as our only search source.

### Common Crawl — data source, not a search service

Official access: https://commoncrawl.org/get-started

- Crawl archives and index files are publicly accessible without an AWS account.
- The archive is WARC data, not a ready-made full-text search API.
- Downloading, parsing, deduplicating, indexing, retaining and serving those records still consume bandwidth, CPU, memory and storage.
- Do not mirror the whole archive. Use selective, reproducible subsets and let contributor nodes hold their own corpora.
- Dataset availability does not grant blanket copyright permission to republish page contents; use only permitted metadata/snippets and provide source URLs/takedown handling.

### Stract — useful historical lessons, not selected

Repository: https://github.com/StractOrg/stract

- Independent crawler and index, with strong customization and ranking ideas.
- Mycel's research documents Stract as archived in April 2026. Verify repository status before relying on it.
- Its history reinforces the risk of maintaining a search engine without sustainable infrastructure and contributors.

## Architecture decision

Proceed with a federation of complete nodes, not a central index and not a DHT keyword index.

Every node implements the same versioned search API. The API contract is singular; the network may have multiple node endpoints. Query coordination should fan out to a bounded set of healthy, trusted nodes, enforce a strict deadline, deduplicate canonical URLs, and merge rankings using reciprocal-rank fusion rather than comparing raw BM25 scores across different indexes.

Each node owns its finite storage budget. The network's total index capacity can grow only when contributors add storage. No user phone is silently used as a crawler, index host, relay, or background worker.

## Unresolved blockers before implementation can be called viable

1. Where do the first three independent, always-on contributor nodes come from?
2. How are peer endpoints discovered and refreshed without one always-on Mobster-owned registry?
3. What relay/transport is available at ₹0 for nodes behind NAT, and what are its availability/terms?
4. What minimum index corpus gives acceptable English/Hindi and India-specific result coverage?
5. What is the measured bytes-per-document footprint across WARC, SQLite and the derived index?
6. How do we cap replication and storage while recovering from contributor churn?
7. What abuse resistance prevents spam, malicious pages, SSRF, poisoned shards and query floods?
8. What copyright, robots.txt, noindex, privacy and takedown rules govern crawling and snippets?

If the first three questions have no workable zero-cost answer, we must not integrate a pretend search engine into Mobster.

## Source links

- Mycel README and architecture: https://github.com/splch/mycel
- Mycel benchmark methodology: https://github.com/splch/mycel/blob/main/docs/BENCHMARKING.md
- Mycel roadmap: https://github.com/splch/mycel/blob/main/docs/ROADMAP.md
- Mwmbl README: https://github.com/mwmbl/mwmbl
- Mwmbl volunteer crawler: https://github.com/mwmbl/crawler-extension
- Common Crawl access: https://commoncrawl.org/get-started
- YaCy: https://github.com/yacy/yacy_search_server
- Stract: https://github.com/StractOrg/stract
