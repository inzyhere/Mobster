# Mobster Search Node — first executable milestone

This crate is the first isolated implementation milestone. It is a local full-text index and HTTP search API, not yet a crawler or a federated network.

## Requirements

- Rust stable toolchain (edition 2024).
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
cargo run -- serve ./data 127.0.0.1:8787
```

The JSONL format is one JSON document per line:

```json
{"url":"https://example.org/","title":"Example domain","body":"Example content for search.","fetched_at":1796601600}
```

## API

- `GET /healthz`
- `GET /v1/search?q=example&page=0&limit=10`

Only HTTP and HTTPS URLs are accepted during ingestion. Search query length, page number, and page size are bounded.

## Current limitations

- No network crawler yet.
- No WARC archive yet; JSONL is a temporary deterministic ingestion format.
- No federation or peer discovery yet.
- No authentication, TLS termination, or public-network deployment.
- No production performance or search-quality claims.
- The index and source JSONL corpus are local finite storage; capacity is not unlimited.

This milestone exists to make the indexing and query path executable and testable before adding crawling, durable WARC storage, or federation.
