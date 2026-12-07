# Crawler design and safety requirements

**Status:** A bounded single-node crawler is implemented in source and exposed through `crawl-once` and `crawl-run`. It has not been compiled or exercised against a live test site. Production qualification remains incomplete.

## Implemented source behavior

- `crawl-once <url> [data-dir]` queues and processes the specified URL.
- `crawl-run <seed-url> <max-pages:1-1000> [data-dir]` processes a bounded queue, discovers HTML anchor links, robots.txt Sitemap directives, sitemap XML entries and basic RSS/Atom links, then waits up to 60 seconds for delayed work.
- SQLite persists normalized URL frontier state, leases, retries, per-origin scheduling, robots responses, successful-completion timestamps and per-page ETag/Last-Modified validators. On recrawl, validators are sent conditionally; HTTP 304 marks the page fresh without archiving or indexing an empty body. `crawl-run` requeues completed pages after seven days, with the requeue batch capped by the requested `max-pages`. The global frontier is capped at one million records; active per-host queue size is capped by the worker; crawl depth is capped at 32.
- Only one active lease per origin is issued. Default politeness delay is at least one second. Robots Crawl-delay is bounded and persisted.
- Lease renewal and all frontier state transitions are fenced by the exact lease deadline and current time; an expired worker cannot complete, retry or fail a job reclaimed by another worker.
- Every HTTP request resolves DNS once, rejects the entire hostname if any answer is non-public, and pins the accepted addresses into a no-proxy reqwest client. DNS, connect and total request timeouts are bounded.
- Automatic redirects are disabled. Up to five redirects are followed manually; every destination is revalidated, DNS-pinned and checked against its own robots policy. HTTPS-to-HTTP downgrade is blocked.
- HTTP response headers are capped at 64 KiB and bodies at 10 MiB. Hop-by-hop and cookie headers are stripped before WARC storage. Compressed entity bodies are rejected.
- Robots responses are cached for 24 hours. The bounded parser supports MobsterBot product-token groups, Allow/Disallow, longest-match precedence, wildcard and terminal-anchor patterns, and Crawl-delay. It is a practical subset, not a claim of full RFC 9309 conformance.
- Robots 404 means no policy file. 401/403 and unexpected statuses deny crawling. Network/parse errors, 429 and 5xx defer work. Numeric and HTTP-date Retry-After values are honored up to one hour.
- HTML anchor and XML sitemap/feed discovery are capped at 1,000 links per document. Up to 20 Sitemap directives per robots file are queued. Unsafe schemes/private IPs, duplicate normalized URLs, rel=nofollow, robots nofollow and URLs beyond depth 32 are excluded.
- WARC replay resolves a safe HTML `rel=canonical` declaration against the fetched page and indexes the canonical URL; malformed or unsafe declarations fall back to the fetched URL. It does not verify the target or resolve publisher disagreements.
- WARC replay classifies HTML pages as video-bearing when public `og:video` / `twitter:player:stream` metadata, a video/source element, recognized embed iframe, or VideoObject content metadata is present. The search API supports `kind=video` and returns the source page URL. It never stores an expiring media URL as durable index data.
- X-Robots-Tag and HTML robots/MobsterBot noindex directives are honored during index replay. Noindex pages remain in WARC but are not added to Tantivy.
- HTTP responses are appended to the locked WARC archive before the frontier job is marked complete. WARC replay indexes successful text/html and text/plain identity-encoded responses. Video classification is metadata-based and does not verify playback.

## Required fetch safety

1. Accept only HTTP and HTTPS; reject credentials, fragments for identity, unusual ports and malformed hosts.
2. Resolve hostnames before connecting; reject loopback, private, link-local, multicast, unspecified, reserved and metadata-service addresses.
3. Reject a hostname if any DNS answer is non-public. Pin the accepted addresses in the HTTP client's resolver; do not perform a second resolution after validation.
4. Disable proxy environment settings and automatic redirects. Repeat URL validation, DNS validation and pinning for every redirect.
5. Check robots policy for the original URL and every redirect destination before fetching page content.
6. Keep the crawler worker separate from any public user-supplied URL-fetch endpoint.

## Remaining limitations

- The worker is sequential and CLI-driven, not an always-on daemon. There is no global worker semaphore, crawler admin API or production crawl observability.
- Freshness recrawling uses one fixed seven-day interval rather than page-specific change rates. Conditional HTTP requests reduce transfer for unchanged pages when the origin supports validators. Query-parameter/calendar trap detection is not implemented.
- The HTML parser is lightweight, not a standards-compliant HTML5 parser. It extracts basic anchor links and visible text; meta descriptions, language hints and JavaScript-rendered content are not supported.
- Compressed response bodies are rejected. There is no browser-grade decompression or content pipeline.
- WARC append and SQLite link enqueue are not one atomic transaction. Recovery behavior under process crashes is source-tested only; full power-loss and directory-entry durability are not established.
- The crawler and Rust test suite have not been compiled or executed in this environment.

## Acceptance tests before arbitrary public crawling

- Robots allow/disallow groups, longest-match precedence, wildcard/end-anchor behavior, malformed and oversized files, 404, 401/403, 429 and 5xx.
- Cross-origin redirects, redirect loops, downgrade attempts and robots checks on each destination.
- DNS answers containing private IPs, DNS rebinding simulation and pinned resolver behavior.
- IPv4 and IPv6 private/reserved address coverage.
- Missing/oversized Content-Length, chunked responses, oversized bodies, compressed responses and slow streams.
- HTML noindex/nofollow and X-Robots-Tag.
- Duplicate URLs, URL normalization, link extraction from hostile/malformed HTML.
- Seven-day recrawl eligibility, bounded requeue batches, and successful-fetch timestamps surviving a frontier database restart.
- Per-origin concurrency and persisted crawl delay after restart.
- Disk full, interrupted WARC append, partial gzip member, SQLite crash recovery and reindex-from-WARC.

Do not launch a broad crawler until these tests pass in a real Rust build and controlled integration environment.


## Video discovery boundary

This first video-indexing slice can only classify what the crawler actually reaches and what a page exposes in its fetched HTML. It does not execute JavaScript, enumerate Instagram/Facebook/X/LinkedIn feeds, bypass sign-in, or provide complete web coverage. Social-platform discovery still needs permitted public APIs or explicit public feeds. The index is not yet connected to Mobster's Android search/feed.
