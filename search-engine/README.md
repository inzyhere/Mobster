# Mobster Search Engine

This directory is an isolated, standalone search-engine project for Mobster.

**Status: local Rust crawler/index/API prototype with continuous CLI worker, publisher-metadata extraction and rebuild support. The Android Web tab now has a native Mobster Directory client scaffold, but no reachable HTTPS search endpoint is configured. Not production-ready.**

## Non-negotiable constraints

- Zero expenditure: no paid APIs, hosting, storage, subscriptions, trials that require payment details, or surprise billing.
- No Render dependency.
- No search workload, index storage, or crawler work on Mobster users' phones.
- No dependency from video playback, downloads, authentication, or the existing Mobster backend on search availability.
- One stable search API contract. Multiple independently operated nodes may implement that same contract.
- Performance and coverage must be measured before a live endpoint is connected to the Android client.
- The Android client reads `MOBSTER_SEARCH_API_BASE_URL` from a Gradle project property. Leave it unset until a secure, reachable, authenticated/rate-limited service exists; the current loopback-only node cannot serve Android devices.

## Current direction

Investigate a federation of complete search nodes rather than a single central index or a DHT-partitioned global index.

Each node owns its crawler, durable document archive, local full-text index, ranking, and HTTP API. Trusted nodes can exchange immutable crawl shards and answer federated queries. The Mobster client uses one API contract and can query a changing set of healthy nodes.

The source includes a local crawler, WARC archive, Tantivy index and loopback API. It also includes a continuous single-worker crawler command and safe index rebuild from WARC. Peer federation is implemented in source for signed challenge-response, signed search requests/responses, DNS-pinned HTTPS transport, explicitly trusted peers, bounded fan-out and reciprocal-rank fusion. It is not publicly reachable: the node rejects non-loopback binding, no live peer or production seed directory is configured, and shard replication is not implemented. A standalone directory server binary now exists in source but has not been deployed or independently verified. The Android Web tab has a native client scaffold, but no public HTTPS endpoint is configured. Source implementation is not proof of compilation, test execution, production readiness or global coverage.

## Local node CLI

- `init [data-dir]` creates the local index and persistent node identity.
- `peer-advertise <https-base-url> [data-dir] [operator-label] [ttl-seconds]` prints a signed public advertisement (default TTL: seven days).
- `peer-import <advertisement.json> [data-dir]` imports an advertisement as an untrusted candidate. `peer-sync <https-directory-url> [data-dir]` fetches bounded directory snapshot pages and independently verifies each advertisement before registering it as a candidate.
- `peer-approve <node-id> [data-dir]` explicitly approves a candidate for federation.
- `peer-list [data-dir]` and `peer-revoke <node-id> [data-dir]` inspect and revoke trust.\n- `mobster-directory [data-dir] [127.0.0.1:8788]` runs the separate SQLite-backed seed directory API (`GET`/`POST /v1/directory/peers`, signed-owner `DELETE /v1/directory/peers/{node_id}`, and `/healthz`). It binds to loopback only; public use requires a TLS reverse proxy with IP/network-level rate limits and operational abuse controls.

The peer-advertise command does not make a node publicly reachable. The service still binds to loopback only; a public HTTPS endpoint and independent operational/security review are prerequisites.

## Contributor onboarding

- [Local node operator quick start and safety limits](CONTRIBUTOR_GUIDE.md)

## Read next

- [Architecture and feasibility gates](ARCHITECTURE.md)
