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
