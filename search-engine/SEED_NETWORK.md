# Mobster Seed Network — protocol and trust model

**Status:** local protocol implementation in progress; no public seed directory or live peers exist yet.

## Goal
Anyone may operate a Mobster search node and request admission. Permissionless means any operator may apply and run a node; it does not mean arbitrary Internet endpoints are queried automatically.

## Roles
- Node operator: runs the crawler/index/API and controls crawl policy, storage and bandwidth.
- Seed directory: optional discovery service publishing signed node advertisements. It is not a search provider and cannot make a node trusted merely by listing it.
- Client/coordinator: validates advertisements and queries only locally trusted peers.
- Peer: serves bounded search requests and proves possession of its identity key.

There is no mandatory central directory. Operators may exchange signed advertisements out of band or configure multiple directory URLs. Directory failure must not disable already configured peers.

## Operator CLI

- `init [data-dir]` creates the local index and persistent node identity.
- `peer-advertise <https-base-url> [data-dir] [operator-label] [ttl-seconds]` signs a public HTTPS node advertisement and prints JSON to stdout. Default lifetime is seven days; maximum is 30 days.
- `peer-import <advertisement.json> [data-dir]` imports a signed advertisement as an untrusted candidate.
- `peer-approve <node-id> [data-dir]` explicitly approves a candidate; `peer-list` and `peer-revoke` inspect and revoke trust.

The advertisement contains only public identity material. Never share `node-ed25519.key`. Exporting an advertisement does not make a node publicly reachable: the service remains loopback-only until public exposure is separately reviewed and enabled.

## Cryptographic node identity
- Generate an Ed25519 keypair locally on first node initialization.
- Node ID is lowercase hex SHA-256 of the 32-byte Ed25519 public key.
- The private key never leaves the node data directory; use owner-only file permissions where supported.
- Never derive identity from DNS, IP address, GitHub account, email or editable label.
- Key rotation creates a new identity. Continuity requires an old-key-signed rotation statement; otherwise fresh trust approval is required.

## Signed advertisement v1
Each advertisement carries protocol version, node ID, public key, HTTPS base URL, issued-at and expiry timestamps, API versions, capabilities, an untrusted operator label, and an Ed25519 signature over canonical JSON.

Validation: recompute the fingerprint; verify signature; enforce expiry and clock-skew bounds; require clean HTTPS; reject credentials, nonstandard ports, IP literals, private/reserved/metadata destinations; revalidate DNS and every redirect at connection time; bound payload sizes, peer counts and endpoint lengths.

A valid signature proves control of a key, not honesty, safety, index quality or operator identity.

## Admission and trust
- Registration is open; a valid operator may publish an advertisement without prior membership.
- New advertisements enter candidate state, never the trusted query set.
- User/operator explicitly approves a candidate or pins its node ID/public key.
- Trust can be revoked locally at any time.
- Reputation, uptime and directory presence are advisory and never replace key pinning.
- UI must distinguish candidate, trusted, unavailable and revoked peers.

## Query protocol
- Only trusted peers receive queries.
- HTTPS plus signed challenge-response proves endpoint control of the pinned node key; TLS alone is not node identity.
- The current challenge endpoint is `POST /v1/peer/challenge`. The requester sends its node ID, public key, fresh 32-byte random nonce, timestamp and Ed25519 signature. The responder returns its node ID, public key, the exact nonce, response timestamp and Ed25519 signature.
- Challenge signatures use domain-separated v1 payloads. Both timestamps are limited to a 120-second clock-skew window; the responder signature binds the requester identity, both timestamps and nonce. The caller must compare responder ID and public key against its locally pinned values.
- The challenge endpoint has a 4 KiB request-body cap and an eight-request in-process concurrency ceiling. The signed search endpoint is `POST /v1/peer/search`, with a 64 KiB body cap and four concurrent peer-search handlers. It accepts a signed query bound to the intended responder identity, enforces a 512-character query and 1–20 result limit, and returns a signed response bound to the requester and request nonce. A bounded in-memory nonce cache rejects duplicate signed requests.
- The outbound caller uses the same DNS-pinned HTTPS client for challenge and search, verifies the challenge against the locally pinned node ID/public key before sending the query, and verifies the signed response and nonce before accepting results. Redirects and ambient proxies remain disabled.
- Outbound peer transport resolves the hostname, rejects the entire result set if any DNS answer is non-public, pins the accepted addresses into the HTTP client, disables redirects and ambient proxies, and applies connection/total timeouts. This prevents a second DNS lookup from silently changing the destination.
- Requests include nonce, timestamp, bounded query parameters and short expiry.
- Responses sign request ID/nonce, node ID, timestamp and bounded result payload.
- Reject replayed, stale, oversized, malformed or incorrectly signed responses.
- Current fan-out loads only locally trusted, unexpired registry entries, queries at most eight peers concurrently, bounds peer responses to 64 KiB and 20 results, and marks failed trusted peers unavailable. A failed peer is not silently restored to trusted state.
- Skip unavailable peers for that query; do not automatically revoke trust.
- Merge ranked lists using reciprocal-rank fusion; never compare raw BM25 scores across indexes.
- Deduplicate canonical public HTTP(S) URLs and diversify hosts.

## Abuse controls and privacy
- Query fan-out is opt-in at the node/operator level.
- Never forward account identifiers, cookies, device IDs, precise location or browser history.
- Send only query and required pagination/filter fields.
- Inbound peer challenge requests are limited to 10 per minute per signed requester identity; signed peer-search requests are limited to 20 per minute per requester identity. The in-memory limiter tracks at most 4,096 identities and fails closed when full. These identity-based limits are not a substitute for IP/network-level controls before public binding.
- Peer challenge concurrency is capped at eight and peer-search concurrency at four. Failed outbound peers transition from trusted to unavailable, which acts as a fail-closed circuit breaker: they are skipped until a fresh advertisement is imported and an operator explicitly approves them again.
- Federation currently applies only to page zero of general/web search; video-only requests and later pages remain local to avoid mixing incompatible result sets.
- Federation v1 is search-only. Do not accept peer crawl commands, shard transfer or remote crawl control.
- Never execute remote code or install plugins due to peer discovery.
- Render result text safely; peer responses are untrusted data, not trusted HTML.

## Directory behavior
The directory is an optional signed-advertisement bulletin board, not a root of trust. It may accept signed advertisements, enforce size/rate/expiry limits, publish candidates and remove expired/withdrawn entries. It must not silently approve peers, proxy searches, claim online status without fresh health checks, or distribute executable code/crawl instructions.

Directories can be mirrored. Clients should support multiple configured directory URLs and cache still-valid advertisements.

## Operational reality
No production seed directory, verified public peer endpoint or contributor node is configured in this repository today. Do not add fabricated endpoints. A directory needs an independently operated HTTPS service and abuse controls; a node needs an always-on host, storage and bandwidth. Local development may use manually configured peers on a private test network. Production admission remains disabled until identity and transport tests pass.

## Implementation status and remaining order
1. Implemented in source: Ed25519 node identity persistence, signed advertisements, local candidate/trusted/unavailable/revoked registry, signed challenge-response, bounded signed search messages, challenge-before-query transport, trusted-peer fan-out and RRF fusion.
2. Added handler-level two-node integration coverage for signed advertisement registration, explicit approval, signed challenge-response, signed search response and replay rejection. This does not yet exercise the public HTTPS/DNS-pinned transport. Implemented in source: local CLI trust controls (`peer-import`, `peer-list`, `peer-approve`, `peer-revoke`), identity-based inbound request limits, and fail-closed unavailable-peer circuit breaking. Still required: IP/network-level limits, end-to-end multi-node tests for DNS rebinding/redirects/timeouts/partial outages, and independent compilation/test verification.
3. Still required before public binding: operational TLS deployment, abuse controls, rate budgets, observability, operator opt-in and review of the complete public attack surface.
4. Optional later work: independent signed-advertisement directory service and client. No central directory is required for manually exchanged advertisements.

No public-network deployment or production-readiness claim is implied.