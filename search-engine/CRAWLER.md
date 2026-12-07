# Crawler design and safety requirements

**Status:** A bounded single-node crawler is implemented in source and exposed through `crawl-once` and `crawl-run`. It has not been compiled or exercised against a live test site. Several production-grade crawler capabilities remain out of scope.


## Implemented source behavior

- `crawl-once <url> [data-dir]` queues and processes the specified URL. `crawl-run <seed-url> <max-pages:1-1000> [data-dir]` processes a bounded queue, discovers HTML anchor links and waits up to 60 seconds for delayed jobs.
- Each request uses a fresh no-proxy HTTP/1 client with Rustls, DNS resolution timeout, pinned public IP addresses, bounded connect/request timeouts, a 64 KiB response-header cap and a 10 MiB body cap. Compressed entity bodies are rejected for now.
- Redirects are manual and limited to five hops. Every destination gets its own URL validation, DNS pinning and robots decision. HTTPS-to-HTTP downgrade is blocked.
- The robots parser supports product-token groups, Allow/Disallow, longest-match precedence, wildcard and end-anchor patterns, and a bounded Crawl-delay. It is a pragmatic subset, not a claim of full RFC 9309 conformance.
- HTML anchor discovery is limited to 1,000 links per page; unsafe schemes/private IPs, duplicate URLs, `rel=nofollow`, robots nofollow and URLs beyond depth 32 are excluded. `X-Robots-Tag` and HTML `noindex` are honored during index replay.
- WARC responses are appended before the frontier job is marked complete. WARC replay indexes only successful text/html and text/plain identity-encoded responses.

## Purpose

The crawler supplies the node's own index. It must be polite, bounded, reproducible and safe to operate. It is not a general-purpose URL fetch proxy.

## Required fetch pipeline

1. Parse and normalize the URL. Accept only HTTP/HTTPS; reject credentials, fragments for identity, unsupported ports where policy requires, and malformed hosts.
2. Resolve the hostname before connecting.
3. Reject loopback, private, link-local, multicast, unspecified, reserved and metadata-service IP ranges. If any DNS answer is non-public, reject the hostname.
4. Pin the validated DNS answers into the HTTP client's resolver for that request. Do not resolve a second time after validation.
5. Disable automatic redirects. Follow redirects manually with a small fixed hop limit; repeat URL validation, DNS validation and pinning for every hop. Reject HTTPS-to-HTTP downgrade unless an explicit policy allows it.
6. Fetch and cache robots.txt per origin. Follow only bounded, revalidated redirects. Fail closed and defer on network errors, 5xx and 429. A 404 means no policy file; 401/403 and other unexpected statuses deny crawling. Bound robots.txt response size to 512 KiB.
7. Parse rules for the MobsterBot product token. The implemented subset respects Allow/Disallow, longest-match precedence, wildcard and terminal-anchor patterns, and Crawl-delay. Sitemap directives are not implemented. Index replay honors HTML meta robots and X-Robots-Tag noindex; link discovery honors nofollow.
8. Enforce one active lease per origin and a minimum one-second delay. Persist next-eligible-fetch time so restarts do not reset politeness. Exponential backoff is used for failures; Retry-After parsing is not yet implemented.
9. Enforce DNS/connect/request timeouts, response header/body caps, identity-only content encoding, redirect caps, URL length caps, crawl depth caps, per-host active queue caps, and a global frontier cap. A global worker concurrency semaphore is not yet implemented; `crawl-run` is sequential.
10. Extract basic anchor links without executing JavaScript. Title and body extraction occur during WARC replay. Meta description, canonical URL, language hints and browser-grade HTML parsing are not implemented.
11. Append each HTTP response to a gzip-member WARC archive before marking the frontier job complete. WARC replay rebuilds the local Tantivy index from supported responses.
12. SQLite persists frontier state and discovered links, but WARC append and SQLite link enqueue are not one atomic transaction. Duplicate URL identity is normalized URL, not content hash.
13. Automatic freshness-based recrawling and query-parameter/calendar trap detection are not implemented.

## SSRF and DNS-rebinding protection

Checking only literal IP addresses is insufficient. A hostname can resolve to a private address or change answers between validation and connection. The implementation must:

- Resolve with the system resolver.
- Require every returned address to pass the public-address policy.
- Pin those exact addresses with reqwest ClientBuilder resolve_to_addrs.
- Disable automatic redirects and repeat the entire validation process on every hop.
- Reject userinfo in URLs and unusual ports by default.
- Keep the crawler API separate from any public user-supplied URL fetch endpoint.

Reference: https://docs.rs/reqwest/latest/reqwest/struct.ClientBuilder.html

## Robots implementation

The current source uses a small in-house bounded parser for the MobsterBot product token. It supports common group and path directives but is not a complete RFC 9309 implementation; percent-encoding edge cases and some parser semantics require further qualification.

The crawler currently applies a conservative policy:
- 2xx: parse response.
- 404: treat as no robots file.
- 401/403 and unexpected 4xx: deny crawling.
- 429/5xx and network/parse errors: defer and retry.
- always send the descriptive `MobsterBot/0.1` User-Agent.

References:
- https://docs.rs/texting_robots/latest/texting_robots/
- https://docs.rs/texting_robots/latest/texting_robots/struct.Robot.html

## HTML extraction

Use a non-executing HTML parser. Do not run scripts or render arbitrary pages in a headless browser in the initial crawler. Extract only:
- title
- meta description
- canonical link
- language hints
- visible text from main/body with size caps
- same-host and permitted outbound links
- meta robots and rel attributes

JavaScript-rendered pages will be incomplete by design in the first version. Do not disguise that limitation.

## Storage and recovery

- Store raw HTTP response bytes in WARC gzip members.
- Store fetch metadata, URL frontier, robots cache and host scheduling state in SQLite.
- Store full-text search data in Tantivy.
- WARC is authoritative. SQLite catalog and Tantivy index must be rebuildable from WARC.
- Apply per-node disk quotas and stop crawling cleanly before exhausting the filesystem.
- Shards must be immutable after sealing, checksummed, and transferred only from explicitly trusted peers.

## Acceptance tests before crawling arbitrary public URLs

- Robots disallow and allow precedence.
- Robots unavailable, 404, 429 and 5xx behavior.
- Cross-origin redirects and redirect loops.
- DNS answers containing private IPs.
- DNS rebinding simulation and pinned resolver behavior.
- IPv4 and IPv6 private/reserved address coverage.
- Content-length absent, oversized bodies, compressed bombs and slow streaming bodies.
- HTML meta noindex/nofollow and X-Robots-Tag.
- Duplicate URLs, canonical URLs and tracking parameters.
- Per-origin concurrency and persisted crawl delay after restart.
- Disk full, interrupted WARC write, partial gzip member, SQLite crash recovery and reindex-from-WARC.
- Hostile HTML and malformed encodings.

No broad crawler launch until these tests pass.
