# Mobster Search API contract

**Version:** v1 prototype  
**Status:** Local-node API only; not approved for public production exposure. Android has a native client scaffold for this contract, but no endpoint is configured.

## Transport

The prototype serves HTTP on loopback only. Binding to a non-loopback address is rejected until authentication, TLS termination, rate limiting, abuse controls and operational monitoring exist.

Default address: 127.0.0.1:8787

The Android client expects the base URL through the Gradle project property `MOBSTER_SEARCH_API_BASE_URL` and calls the versioned `/v1/search` route over HTTPS. Do not point a production app at loopback: `127.0.0.1` on Android refers to the phone itself. Do not put provider credentials or private node credentials in the app.

## Health

GET /healthz

Success response:

    {
      "status": "ok",
      "service": "mobster-search"
    }

This endpoint reports process health only. It does not claim that the crawler, federation or index freshness is healthy.

## Operational status

GET /status

Returns local operational counters, including the indexed document count, WARC archive size and modification time, last indexed WARC byte offset, estimated unindexed archive bytes, whether the checkpoint is ahead of the archive, and SQLite frontier counts (queued, leased, done, failed). The byte difference is an operational estimate, not a guarantee that all trailing bytes form complete WARC records. It is intended for the local operator and does not reveal URLs, page contents, secrets, or peer credentials. A missing WARC archive is reported as null bytes; an unreadable/corrupt checkpoint or frontier returns 500 rather than silently reporting a false zero. Like the rest of this prototype API, the endpoint is loopback-only.

## Search

GET /v1/search?q={query}&page={page}&limit={limit}&kind={kind}

Parameters:
- q: required UTF-8 query, maximum 512 Unicode characters.
- page: optional zero-based page, default 0, capped at 100.
- limit: optional result count, default 10, clamped to 1–20.
- kind: optional `video` or `web` filter. Omit it to search all indexed pages.

Success response:

    {
      "query": "robots",
      "page": 0,
      "has_more": false,
      "results": [
        {
          "title": "Robots Exclusion Protocol",
          "url": "https://example.org/robots",
          "domain": "example.org",
          "snippet": "The Robots Exclusion Protocol...",
          "content_type": "web",
          "video_description": null,
          "thumbnail_url": null,
          "duration": null,
          "published_at": null
        }
      ]
    }

Web-result duplicate clusters may include an optional `alternate_sources` array. Each entry contains the alternate page's `title`, `url` and `domain`; the highest-ranked matching page remains the representative result. The field is omitted when empty, so existing v1 clients can ignore it without a response-shape break. Clustering uses exact indexed-content fingerprints first, then full-page SimHash, then the conservative legacy preview-overlap fallback. Video results are not clustered by this web-page deduplication pass. Alternate URLs are ordinary untrusted search destinations: clients must display them as links and must not auto-open them. Video results also include nullable `video_description`, `thumbnail_url`, `duration` and `published_at` fields. A page declaring multiple source-bearing JSON-LD `VideoObject` entries can produce up to 20 separate results; each result retains the same source page URL, so the API does not yet expose a distinct per-video playback URL. Archived Google Video Sitemap XML can also produce up to 20 video results per sitemap. Each uses the validated page `<loc>` URL and publisher metadata; media/player URLs are not stored. Web results return null for those fields. Only indexed HTTP/HTTPS URLs are returned. The server does not invent missing metadata. `kind=video` returns pages classified from public video metadata during WARC replay; it does not guarantee that the page's media is still playable. Results are initially ordered by Tantivy's BM25 relevance score with a title-field boost. A bounded freshness multiplier (maximum +15%, decaying exponentially with a 30-day time constant) is applied only to records with a valid fetch timestamp; older/imported records without timestamps retain pure BM25 ordering. The candidate window is then diversified so the first result from each host is preferred before additional results from already-seen hosts. Pagination is applied after this deterministic diversification. This is a basic relevance baseline, not a trained ranking model or a measured quality claim.

## Errors

- 400: empty query, query longer than 512 Unicode characters, unsupported `kind`, or query parser rejected the expression.
- 500: index/search worker failure.
- 503: all four search workers are occupied, the semaphore is closed during shutdown, or search capacity is otherwise unavailable. Requests do not wait in an unbounded queue; clients may retry shortly.

## Resource protection

- Query length is bounded; oversized queries are rejected rather than silently truncated.
- Page and result count are bounded.
- At most four blocking search workers run concurrently in the prototype.
- Requests fail fast with 503 when all four worker slots are occupied; they do not accumulate in an unbounded semaphore wait queue.
- Tantivy operations run on Tokio blocking workers, not on the async executor.
- The API is loopback-only.

## Deliberately absent

- Public user authentication and public Internet exposure. Peer-to-peer authentication exists for explicitly trusted nodes, but it does not authorize public API access.
- Per-origin crawler telemetry, measured corpus freshness, and partial-network metadata.
- Public peer discovery/seed-directory service and automatic peer selection.
- Shard replication and cross-node index synchronization.
- Provider fallback.
- Ads, sponsored results or analytics.
- Search suggestions and autocomplete.
- Any live dependency from Mobster's existing backend or Android app. The Android client scaffold is present but has no configured endpoint.

These are not forgotten features. They are excluded until the underlying engine is proven and each addition has a clear user benefit.


The video metadata field additions make older Tantivy indexes incompatible with this node version. Rebuild/re-ingest an older prototype index rather than deleting it automatically; the node deliberately refuses incompatible indexes.

Release connectivity: the peer directory (`/v1/directory/peers`) is not the search API. Do not configure it as MOBSTER_SEARCH_API_BASE_URL. Use `python -m backend.mobster.release_check --search-origin <HTTPS search API origin>` to probe the response contract. A valid response does not establish global coverage. Do not disable loopback restrictions to satisfy the check.

## First-party gateway (not deployed)

The existing Python platform API now has an opt-in `/v1/search` gateway to the Rust node on the same machine at `127.0.0.1:8787`. Keep `mobster-search serve <persistent-data-dir> 127.0.0.1:8787` supervised locally and terminate HTTPS at the existing platform ingress. Enable `MOBSTER_SEARCH_GATEWAY_ENABLED=true` only after confirming a populated index, persistent storage, trusted ingress, and sufficient capacity. Configure the Android search origin to that HTTPS platform origin, not the directory. Existing database middleware applies 30 requests/minute per client and 120/minute across clients as initial limits, failing closed if the limiter is unavailable. The gateway bounds requests/results and concurrency and cannot proxy arbitrary hosts, credentials, redirects or environment proxies. No new infrastructure deployed. Existing Mwmbl fallback is disabled in release builds and requires explicit debug opt-in (`-PMOBSTER_ALLOW_EXPERIMENTAL_MWMBL=true`). Federation remains limited to approved peers and existing node policy; corpus coverage and deployment are unverified. The current Render directory container does not include the search node. A persistent host independent of limited free Render capacity is still required. Gateway is not a complete production ingress or a proof of scalability.


## Platform video-only replacement (PR #34, not yet deployed)

The platform gateway now treats legacy kind=web and omitted kind as video search, and returns typed watch-page metadata only. It uses the existing PostgreSQL publisher-video serving index (migration 050), optional co-located Rust video index, and bounded public PeerTube/Internet Archive metadata retrieval. Suggestions use first-party indexes only. The Android Web videos tab uses feed cards and private engagement-based tie breaking. Signed next_cursor tokens bind the query, limit and per-source continuation; video_id is the canonical cross-page deduplication key. No stream URL or download authorization is implied. Production index ingestion, end-to-end validation and deployment remain pending. The standalone Rust prototype's earlier API is unchanged. See docs/MOBSTER_VIDEO_SEARCH_REPLACEMENT.md.
