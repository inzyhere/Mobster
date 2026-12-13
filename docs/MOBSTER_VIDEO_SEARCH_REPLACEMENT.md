# Mobster video search — staged replacement

## Root cause
The production Web route sent generic text queries to Tavily, returned article snippets, and skipped the established engagement profile. The Rust/Tantivy index is already present, but no production evidence demonstrates a populated global video corpus. Its existing video classification can also accept embedded video in articles.

## Release 1
- Replace Tavily and the Android Mwmbl/general-document fallback. Legacy kind=web now has video semantics; suggestions are local-index only.
- Retrieve bounded watch-page metadata from the first-party Tantivy node and public PeerTube/Internet Archive APIs. No paid activation, general-document fallback, arbitrary server URL fetch or download grant.
- Require explicit video classification and watch-like URL/metadata for indexed pages; reject known document hosts and paths. This is a conservative heuristic, not proof of current playability or primary purpose.
- Rank with title relevance, phrase matching, explicit season/episode intent, clip/full-episode distinctions and canonical URL deduplication. Rank within each page; preserve lane page budgets.
- Android Web videos uses existing full-width video cards. Source-page-only entries open their original watch page without a download control. History, watches, likes/saves and negative feedback affect ties in query relevance on-device using the existing account-scoped profile. No history is sent to third-party sources.
- Bounded concurrency and partial results. Automatic near-tail fetching; no general web fallback.

## Next release gates
1. Run backend suite and Android compile; measure real requests and representative exact-episode, general topic, regional language and ambiguous queries. Do not claim Google-level coverage.
2. Make ingestion stricter: single prominent watch page, publisher video sitemap and structured VideoObject with source evidence. Respect robots, terms, rights and regional availability. Persist index and checkpoint on a budget-verified durable deployment.
3. Add supported official provider metadata and native Mobster video lanes. Normalize provider ID, canonical watch page, artwork, duration, freshness, provenance and playback policy. Signed continuation with stable candidate snapshots, cross-page dedup and explicit partial-lane retries.
4. Integrate shared ranking across video search tabs, keep query relevance dominant, evaluate MRR/nDCG@10, exact episode match, zero-result rate, p95 latency and duplicate rate on curated judgments.
5. Deploy after verification. Render free infrastructure cannot be assumed to host a durable web-scale crawler. Limited coverage is expected until ingestion and hosting are solved.

References: https://developers.google.com/search/blog/2023/12/video-is-the-main-content ; https://developers.google.com/search/docs/appearance/structured-data/video ; https://docs.joinpeertube.org/use/search ; https://archive.org/services/docs/api/ ; https://docs.rs/tantivy/latest/tantivy/

## Durable first-party serving index
Migration 050 adds a PostgreSQL full-text index on publisher video titles, canonical URL identity, episode metadata and freshness. The production API will query this existing Neon database without requiring a Rust node to be co-located. Rust remains the crawler/index tool; a separate optional retrieval lane can be enabled when a populated node is available. The local trusted importer accepts a bounded publisher video sitemap with same-host watch URL, single video entry, HTTPS thumbnail and content/player evidence. It stores only watch-page metadata. Re-import fresh sitemaps; rows older than 30 days are excluded. No public ingestion endpoint or arbitrary network fetch. Dry-run: `PYTHONPATH=backend python -m mobster.video_index sitemap.xml --publisher-sitemap-url https://publisher.example/video-sitemap.xml`. To apply, select a rehearsal DATABASE_URL and add --apply. The index starts empty: actual publisher ingestion, coverage and performance remain release gates. No credentials or third-party metadata retention assumed.

Brave video search was evaluated, but requires card activation; no new plan activated. YouTube official search has a limited default quota and needs separate compliant configuration. Common Crawl can seed the existing crawl pipeline, not provide a ready keyword video index.

## Continuation
The video gateway now signs a compact, query/limit/lane-bound cursor using the existing server cursor secret. Each lane advances only on success and retires after a bounded number of failed attempts; successful lanes are not restarted. Stable canonical video IDs enable cross-page deduplication in the Android list. Cursor expiry is 30 minutes; the existing 100-page maximum remains. This is a bounded live-source continuation, not a frozen global candidate snapshot. Upstream ordering can change between requests, so missing/reordered items cannot yet be ruled out. Full global search quality and cursor integration tests remain necessary.

## First real publisher catalogue checkpoint (2026-12-14)
The reviewed publisher catalogue importer supplements video sitemap ingestion. The legacy `publisher_sitemap` field now also carries the actual publisher catalogue URL, not an invented sitemap. A small NASA+ catalogue fixture contains three official watch pages, publisher titles, run times, dates and thumbnail references taken from their pages. Sources: https://plus.nasa.gov/ and the three video URLs in the fixture. The accessible publisher web snapshots were cached; thumbnails are publisher-linked URLs, not proof of successful playback or current reachability. This fixture is a rehearsal-only seed, not a hardcoded search-result fallback or representative corpus. It may be imported via `PYTHONPATH=backend python -m mobster.video_index search-engine/fixtures/publisher-video-catalogue-nasa.json --publisher-catalogue` (dry run; add --apply only with an explicitly selected database). Bulk live sitemap fetching still requires a network-capable approved crawler. NASA is a limited publisher lane, not general entertainment coverage. No official streaming provider access controls are bypassed.
