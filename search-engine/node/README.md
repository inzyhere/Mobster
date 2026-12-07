# Mobster Search Node — local crawler and federation foundations

This crate contains a local Tantivy search API, a bounded robots-aware network crawler, and trusted-peer result-ranking utilities. The crawler can seed a URL, discover bounded HTML links, archive responses in WARC and replay them into the local index. Federation currently stops at trusted-peer configuration and rank fusion; live peer query transport is not implemented. Rust compilation and runtime tests remain unverified in the current environment.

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

## Initialize and ingest a seed corpus

```sh
cargo run -- init ./data
cargo run -- ingest-jsonl ./fixtures/seed.jsonl ./data
cargo run -- ingest-warc ./data/crawl.warc.gz ./data
cargo run -- serve ./data 127.0.0.1:8787
```

The JSONL format is one JSON document per line:

```json
{"url":"https://example.org/","title":"Example domain","description":"Short page summary (optional and searchable).","body":"Full page text for search.","fetched_at":1796601600}
```

The optional `description` is indexed alongside `body`, so description-only records remain searchable. It is also preferred as the result snippet; when absent, the body supplies the preview.

## API

- `GET /healthz`
- `GET /v1/search?q=example&page=0&limit=10`

Only HTTP and HTTPS URLs are accepted during ingestion. Search query length, page number, and page size are bounded.

## Current implementation status

- Local Tantivy index and HTTP search API implemented in source.
- JSONL seed-corpus ingestion implemented for deterministic development tests.
- `ingest-warc <file.warc.gz> [data-dir]` replays recovered WARC response records into Tantivy; replay is bounded per gzip member and replaces prior records by normalized URL.
- WARC replay currently indexes `text/html` and `text/plain` responses with identity content encoding. HTML comments and script/style/noscript content are excluded, quoted `>` characters in tag attributes are handled, raw-text closing tags require a valid name boundary, text entities are decoded, and the title element is extracted. This remains a lightweight tokenizer, not a standards-compliant HTML5 parser. Declared charsets are decoded through `encoding_rs`; unknown charsets and invalid byte sequences are skipped. Compressed HTTP entity bodies, robust browser-grade HTML parsing, and richer metadata extraction are not yet supported.
- WARC archive operations use an exclusive sidecar lock (`<archive>.lock`) to serialize recovery, replay, and append across cooperating processes. The lock file is intentionally persistent; deleting it while processes may have it open can defeat coordination.
- Append-only gzip-member WARC response writer implemented with bounded member recovery, CRC validation, strict WARC metadata checks (including duplicate-field rejection), and embedded HTTP status/header framing validation. Regression tests are present in source but have not yet been executed.
- WARC recovery retains the contiguous prefix of complete valid gzip members and truncates an incomplete/corrupt final tail; each completed append is followed by a file sync.
- WARC writer rejects response bodies above 10 MiB, aggregate HTTP headers above 64 KiB, target URLs above 2 KiB, and status lines above 128 bytes.
- WARC targets reuse the crawler URL safety policy, rejecting private/local/special destinations as well as unsafe schemes, credentials, and non-standard ports.
- WARC status lines must use HTTP/1.0 or HTTP/1.1 with a three-digit status code; malformed/control-byte status lines are rejected.
- Crawler URL validation rejects local/private/special IPs, unsafe schemes, credentials and non-standard ports; each HTTP request resolves once, rejects mixed public/private DNS answers, pins the validated addresses into a no-proxy Rustls HTTP/1 client, and has bounded DNS/connect/request timeouts.
- JSONL ingestion reuses the crawler URL policy, rejecting localhost, private literal IPs, credentials, unsafe schemes and non-standard ports.
- Full page body is indexed but not stored twice in Tantivy; only a bounded preview is stored for result snippets.
- Search queries execute on bounded blocking workers, not on the async request executor.
- The API fails fast with HTTP 503 when all four search slots are occupied instead of allowing requests to build up in an unbounded wait queue.
- Snippet matching uses original UTF-8 character boundaries so Unicode lowercase expansions cannot produce invalid string offsets.
- JSONL ingestion skips records with empty/oversized titles, URLs over 2 KiB, descriptions over 4 KiB, or bodies over 1 MiB.
- JSONL input is read with an 8 MiB maximum line buffer; oversized lines are discarded without retaining the rest in memory, and ingestion continues at the next line.
- Duplicate normalized URLs within an ingestion batch resolve to the last record; re-ingestion replaces stale content.
- Search rejects queries longer than 512 Unicode characters instead of silently truncating them.

## Current limitations

- A trusted-peer registry and reciprocal-rank fusion module are implemented in source. Peer configuration is operator-pinned and HTTPS-only; results are URL-validated, deduplicated and host-diversified without comparing raw scores across indexes. Network query fan-out, peer identity proof, authentication and signed shard transfer are not implemented yet.
- The SQLite frontier is connected to a bounded crawler worker and CLI. `crawl-once` queues and processes one URL; `crawl-run <seed-url> <max-pages> [data-dir]` processes up to 1,000 queued pages, waits up to 60 seconds for delayed work, and discovers links into the persistent frontier.
- Each page and each redirect destination is checked against that origin's cached robots policy before fetching. Robots redirects are bounded; 429/5xx and network failures defer work. The parser supports product-specific user-agent groups, Allow/Disallow, longest-match precedence, `*`, terminal `# Mobster Search Node — local crawler and federation foundations

This crate contains a local Tantivy search API, a bounded robots-aware network crawler, and trusted-peer result-ranking utilities. The crawler can seed a URL, discover bounded HTML links, archive responses in WARC and replay them into the local index. Federation currently stops at trusted-peer configuration and rank fusion; live peer query transport is not implemented. Rust compilation and runtime tests remain unverified in the current environment.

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

## Initialize and ingest a seed corpus

```sh
cargo run -- init ./data
cargo run -- ingest-jsonl ./fixtures/seed.jsonl ./data
cargo run -- ingest-warc ./data/crawl.warc.gz ./data
cargo run -- serve ./data 127.0.0.1:8787
```

The JSONL format is one JSON document per line:

```json
{"url":"https://example.org/","title":"Example domain","description":"Short page summary (optional and searchable).","body":"Full page text for search.","fetched_at":1796601600}
```

The optional `description` is indexed alongside `body`, so description-only records remain searchable. It is also preferred as the result snippet; when absent, the body supplies the preview.

## API

- `GET /healthz`
- `GET /v1/search?q=example&page=0&limit=10`

Only HTTP and HTTPS URLs are accepted during ingestion. Search query length, page number, and page size are bounded.

## Current implementation status

- Local Tantivy index and HTTP search API implemented in source.
- JSONL seed-corpus ingestion implemented for deterministic development tests.
- `ingest-warc <file.warc.gz> [data-dir]` replays recovered WARC response records into Tantivy; replay is bounded per gzip member and replaces prior records by normalized URL.
- WARC replay currently indexes `text/html` and `text/plain` responses with identity content encoding. HTML comments and script/style/noscript content are excluded, quoted `>` characters in tag attributes are handled, raw-text closing tags require a valid name boundary, text entities are decoded, and the title element is extracted. This remains a lightweight tokenizer, not a standards-compliant HTML5 parser. Declared charsets are decoded through `encoding_rs`; unknown charsets and invalid byte sequences are skipped. Compressed HTTP entity bodies, robust browser-grade HTML parsing, and richer metadata extraction are not yet supported.
- WARC archive operations use an exclusive sidecar lock (`<archive>.lock`) to serialize recovery, replay, and append across cooperating processes. The lock file is intentionally persistent; deleting it while processes may have it open can defeat coordination.
- Append-only gzip-member WARC response writer implemented with bounded member recovery, CRC validation, strict WARC metadata checks (including duplicate-field rejection), and embedded HTTP status/header framing validation. Regression tests are present in source but have not yet been executed.
- WARC recovery retains the contiguous prefix of complete valid gzip members and truncates an incomplete/corrupt final tail; each completed append is followed by a file sync.
- WARC writer rejects response bodies above 10 MiB, aggregate HTTP headers above 64 KiB, target URLs above 2 KiB, and status lines above 128 bytes.
- WARC targets reuse the crawler URL safety policy, rejecting private/local/special destinations as well as unsafe schemes, credentials, and non-standard ports.
- WARC status lines must use HTTP/1.0 or HTTP/1.1 with a three-digit status code; malformed/control-byte status lines are rejected.
- Crawler URL validation rejects local/private/special IPs, unsafe schemes, credentials and non-standard ports; each HTTP request resolves once, rejects mixed public/private DNS answers, pins the validated addresses into a no-proxy Rustls HTTP/1 client, and has bounded DNS/connect/request timeouts.
- JSONL ingestion reuses the crawler URL policy, rejecting localhost, private literal IPs, credentials, unsafe schemes and non-standard ports.
- Full page body is indexed but not stored twice in Tantivy; only a bounded preview is stored for result snippets.
- Search queries execute on bounded blocking workers, not on the async request executor.
- The API fails fast with HTTP 503 when all four search slots are occupied instead of allowing requests to build up in an unbounded wait queue.
- Snippet matching uses original UTF-8 character boundaries so Unicode lowercase expansions cannot produce invalid string offsets.
- JSONL ingestion skips records with empty/oversized titles, URLs over 2 KiB, descriptions over 4 KiB, or bodies over 1 MiB.
- JSONL input is read with an 8 MiB maximum line buffer; oversized lines are discarded without retaining the rest in memory, and ingestion continues at the next line.
- Duplicate normalized URLs within an ingestion batch resolve to the last record; re-ingestion replaces stale content.
- Search rejects queries longer than 512 Unicode characters instead of silently truncating them.

## Current limitations

- A trusted-peer registry and reciprocal-rank fusion module are implemented in source. Peer configuration is operator-pinned and HTTPS-only; results are URL-validated, deduplicated and host-diversified without comparing raw scores across indexes. Network query fan-out, peer identity proof, authentication and signed shard transfer are not implemented yet.
, and Crawl-delay; it is a deliberately bounded subset, not a complete RFC conformance claim.
- HTTP requests are manually redirected (maximum five hops), DNS-pinned per request, HTTPS downgrade is blocked, proxy environment variables are disabled, response headers are capped at 64 KiB, response bodies at 10 MiB, and compressed entity bodies are currently rejected.
- HTML link discovery is capped at 1,000 links per page and the frontier enforces global/per-host queue caps and depth 32. Anchor `rel=nofollow`, robots `nofollow`, `X-Robots-Tag`, and HTML robots/MobsterBot `noindex` directives are respected. HTML extraction remains lightweight rather than a full HTML5 parser.
- Successful responses are appended to the locked WARC archive and replayed into Tantivy. Non-2xx responses are archived but not indexed; noindex responses are retained in WARC but omitted from the search index.
- The crawler, WARC replay, SQLite frontier, robots parser, and federation utilities are source-level only until `cargo test` and `cargo build --release` are run in a Rust 1.85+ environment. No live crawl has been verified. Full power-loss durability and directory-entry durability have not been established.
- Peer discovery is intentionally absent: operators must configure trusted peers explicitly. The current registry does not prove remote node identity or authenticate requests; it is not safe to enable public federation yet.
- No autonomous always-on crawler daemon, sitemap ingestion, browser-grade HTML parser, compressed response decoding, crawler admin API, or production crawl observability.
- No authentication, TLS termination, or public-network deployment.
- No production performance or search-quality claims.
- The index and source JSONL corpus are local finite storage; capacity is not unlimited.

This remains a development prototype. Run the Rust test suite and release build, then exercise crawl-run against a controlled test site before integrating it into Mobster. Do not expose the search API publicly until authentication, TLS termination, abuse controls, and authenticated peer transport exist.
