# Mobster Search Node — crawler and federation foundations

This crate contains a local Tantivy search API plus source-level foundations for a durable crawler frontier and trusted-peer result federation. The frontier is not yet connected to a network fetch worker, and peer rank fusion is not yet connected to network query fan-out. These additions remain uncompiled and unexecuted in the current environment.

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
- Crawler URL validation rejects local/private/special IPs, unsafe schemes, credentials and non-standard ports; DNS resolution helper rejects mixed public/private answers.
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
- A durable SQLite crawl frontier is implemented in source: deduplicated URL enqueue, global/per-host queue caps, depth limits, atomic leases, crash recovery of expired leases, retry/failure transitions, persisted per-origin scheduling state, and a bounded persistent robots.txt cache. It is not yet connected to an HTTP fetcher, robots parser, WARC append, or Tantivy ingestion.
- No network fetch loop yet. The frontier deliberately performs no network I/O; a crawler worker must validate and DNS-pin each request, enforce robots/noindex and redirects, apply origin delays, archive the response, then index it.
- WARC replay, the SQLite frontier, and federation utilities have not been compiled or executed. JSONL remains the deterministic seed-ingestion path. Full power-loss durability and directory-entry durability have not been established.
- Peer discovery is intentionally absent: operators must configure trusted peers explicitly. The current registry does not prove remote node identity or authenticate requests; it is not safe to enable public federation yet.
- No authentication, TLS termination, or public-network deployment.
- No production performance or search-quality claims.
- The index and source JSONL corpus are local finite storage; capacity is not unlimited.

This milestone is still a development prototype. Do not expose it publicly or integrate it into Mobster until the network fetcher, robots/noindex policy, DNS pinning, authenticated peer transport, recovery behavior, and all Rust tests have been executed and reviewed.
