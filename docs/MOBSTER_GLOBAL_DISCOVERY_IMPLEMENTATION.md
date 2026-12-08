# Mobster multi-provider video discovery endpoint — phased implementation

## Delivered

The authenticated `GET /v1/discover/videos` endpoint is a multi-provider search service, not yet the complete global web discovery engine. Its registered adapters include the official YouTube Data API, Internet Archive moving-image search, federated PeerTube search through Sepia Search, and Wikimedia Commons video search.

Query parameters:

- `q` — required search text (2–200 characters)
- `limit` — optional page size (1–20, default 20)
- `cursor` — opaque, query-bound multi-provider continuation cursor
- `region` — optional ISO 3166-1 alpha-2 region code
- `lang` — optional language code

The adapters normalize results into provider-neutral records containing stable provider/content identities, canonical URLs, title, bounded description, creator metadata, publication timestamp, live state and availability state. YouTube thumbnails are accepted only from HTTPS `i.ytimg.com` URLs. The service merges providers in a round-robin order and deduplicates matching canonical URLs after removing fragments and common click-tracking parameters. It rejects invalid schemes, credentials, non-standard ports and private/local IP hosts. Duplicate results retain contributing provider IDs and source/licence attribution records. This is request-time deduplication, with best-effort persistence of returned canonical records.

Live and upcoming broadcasts are identified from the official `snippet.liveBroadcastContent` field. Ordinary search results are labeled `video`, not `long_form`: YouTube search results do not provide enough metadata to reliably distinguish Shorts from long-form videos. A later metadata-enrichment step must make that classification before the mixed feed assigns workload-specific playback behavior.

## Source registry and health

Each registered adapter declares explicit search, pagination and media capabilities. The current registry records video search for all four sources; YouTube additionally advertises live/upcoming search discovery. No provider currently claims reliable Shorts classification.

The service tracks process-local search outcomes: unknown before the first result, unstable after an initial failure, degraded after repeated consecutive failures, and available after a successful search. Unconfigured adapters are excluded from search. A successful request clears the consecutive-failure state. This is an operational signal, not an uptime guarantee or a provider-wide health check.

Health counters are currently in-memory per function instance and are not durable or shared across deployed instances. Persistent source-health aggregation and a separate operational status endpoint remain future work. A provider's declared capabilities describe the adapter contract; they do not guarantee that every returned item is playable.

## Quota and abuse controls

YouTube's current quota documentation assigns `search.list` its own bucket with a default limit of 100 calls per day; each search call costs one unit in that bucket. The backend therefore reserves a maximum of 70 discovery searches per YouTube quota day (midnight Pacific Time) by default, leaving 30 calls of headroom in that separate search bucket. Firestore transactions enforce:

- Shared daily search budget across all accounts
- Per-account daily limit of 20 searches
- Per-account limit of 5 searches per minute

The 100-call default is subject to change and may differ for this Google Cloud project. Reconcile the configured budget with the project's actual Search Queries quota before launch. Quota and rate-limit documents are backend-only under Firestore rules.

## Important boundaries

- The endpoint queries the four registered adapters: YouTube Data API, Internet Archive, PeerTube through Sepia Search, and Wikimedia Commons. It does not query the standalone Rust web crawler/index and must not be described as complete global discovery.
- PeerTube results are limited to records explicitly marked public with a reusable Attribution, public-domain, or CC0-style licence. Private, unknown-licence and non-commercial records are excluded. The adapter returns canonical video pages and metadata; successful search does not prove playback availability.
- Wikimedia Commons is registered in this backend endpoint. It searches file namespace entries, resolves video derivatives through `videoinfo`, validates media hosts, and includes source-page and Creative Commons attribution links. Results with unknown or non-commercial licences are excluded; public-domain records require an explicit public-domain marker when no licence URL is present.
- Canonical search results are upserted into the backend-only `globalDiscoveryContent/{sha256(canonicalUrl)}` collection. Each provider's independent identity, source page, and licence attribution is stored below that record in its `sources` subcollection. Canonical records are keyed by the validated normalized URL; provider records are keyed by a hash of provider ID plus provider content identity/source URL. This avoids putting provider IDs into canonical identity and preserves multiple source records for the same content.
- Every canonical observation updates `lastObservedAt`; each independently keyed source record updates `lastSeenAt` and an `observationState=observed` marker. A later search that sees only one provider does not delete other provider source documents. Provider membership is derived from the source subcollection (bounded to 8 source records per selected result), rather than replacing a potentially larger provider list on every upsert. A missing source in a later search is not treated as proof that the source is unavailable.
- Cached live/upcoming records are eligible for lexical retrieval only when observed within the previous 15 minutes. Older live/upcoming entries are omitted rather than presented as current. Normal video records are retained, but after 30 days without a new observation their returned availability is downgraded to `unknown`; legacy records without an observation timestamp are also treated as `unknown`. They are not deleted. These are conservative read-time freshness rules, not provider playback verification or a background expiry/cleanup job.
- Index writes are bounded to the current result page and use a single Firestore batch. Indexing is best-effort: provider search results are still returned if the batch fails, and a later search can retry the upsert. The response includes a small indexing status/count for observability.
- The first-page search path now also performs a bounded lexical lookup against this collection. It tokenizes the query (maximum 10 terms), uses Firestore `array-contains-any` against stored title/description/creator tokens, reads at most 80 candidate documents, ranks them by exact title, title-term overlap, phrase match and broader text match, and returns at most the requested page size. For each selected candidate it reads at most 8 source records to preserve attribution. Cached results are merged with fresh provider results and deduplicated by canonical URL. Continuation pages skip this index lookup so cached first-page results cannot repeatedly crowd out provider pagination.

This is lexical candidate retrieval, not full-text or semantic search. It has no typo tolerance, language-aware stemming, relevance learning or global backfill. Current results still depend on upstream providers for fresh discovery; the index only reuses content previously observed by Mobster. No stale-record expiry or global ranking across an entire corpus is implemented.
- It does not scrape arbitrary websites, bypass provider restrictions, resolve signed playback URLs, or claim universal coverage.
- Provider errors fail closed with bounded user-facing messages. API keys remain in Secret Manager-backed function configuration and are never returned to clients.
- YouTube's continuation token is passed back to the adapter; callers should treat it as an opaque cursor.

## Next implementation stages

1. Add source-health and provider capability metadata to the registry.
2. Extend freshness handling with a cost-bounded stale-record maintenance policy; current read-time freshness rules do not run a cleanup job or verify playback.
3. Connect the standalone Rust search node through an authenticated, bounded service boundary; it is currently loopback-only and isolated.
4. Add explicit Shorts classification using reliable metadata rather than guessing from titles or duration alone.
5. Verify mixed-feed pagination, partial provider failure, Android integration, deployment and real-device playback.


## Replacement direction

The standalone `search-engine/node` prototype is being developed as a separate public-web indexing engine. Its current video metadata classification and sitemap/feed crawling are source-level foundations only. It is not deployed, federated, or connected to Android. Do not claim that the YouTube endpoint has become universal until a tested search-node network replaces this path.
