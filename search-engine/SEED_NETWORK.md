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

## Directory snapshot API v1 (server and client implemented in source)

A directory is a replaceable discovery source. It publishes candidate advertisements only; it does not authenticate operators, perform peer queries, or grant trust.

### Read endpoint

- `GET /v1/directory/peers?limit=100&cursor=<opaque>`
- Response content type: `application/json`.
- A page contains `protocol_version: 1`, `generated_at`, `next_cursor` (nullable), and `advertisements[]` containing complete signed-advertisement v1 objects.
- Maximum page size: 100 advertisements; maximum response body: 1 MiB; maximum cursor length: 512 bytes.
- Cursor is opaque, directory-specific, short-lived, and must not encode user identity or query history. Clients stop on repeated cursors and cap one sync to 20 pages (2,000 candidates).
- The directory may return `ETag`; clients may send `If-None-Match`. A 304 means reuse the still-valid cached snapshot, not extend advertisement expiry.
- A directory may expose `GET /v1/directory/healthz` for operator monitoring. Health status is not proof that any listed peer is healthy.

### Publication and removal

- `POST /v1/directory/peers` accepts exactly one signed advertisement v1 object. The request body is capped at 16 KiB.
- `DELETE /v1/directory/peers/{node_id}` is an authenticated operator withdrawal. Directories must not allow an unauthenticated caller to withdraw another operator's listing.
- Publication verifies the advertisement signature, node-ID fingerprint, HTTPS endpoint policy, protocol version and expiry before accepting it. Duplicate node IDs with a different key are rejected; one endpoint cannot be claimed by multiple active identities.
- The directory may reject submissions using abuse limits, but it must not rewrite signed fields or extend expiry. Expired entries are omitted from snapshots. Withdrawn entries are omitted on subsequent snapshots.
- Directory operators must publish their own contact/abuse-report policy and retention limits. Replicas should identify their upstream and snapshot age.

### Client validation and trust

- Treat the directory response, pagination metadata, labels, and every advertisement as untrusted input.
- Enforce HTTPS, response-size/page-count/candidate-count limits, JSON depth/field limits, and request timeouts. Do not follow redirects to a different origin; do not use ambient proxies for peer transport.
- Verify every advertisement independently at the local current time. Reject malformed, expired, future-dated, wrong-version, invalid-signature, duplicate-identity, or unsafe-endpoint entries.
- Register valid entries as local `candidate` records only. Directory membership, popularity, uptime claims, TLS certificates, and successful directory fetches never auto-approve a peer.
- Keep manually configured peers working if a directory is offline. Support multiple directory origins and isolate their failures.
- Cache advertisements only until their signed `expires_at`; a fresh directory snapshot must not extend an individual advertisement's signed lifetime.
- Do not send search queries, account data, device identifiers, cookies, location, or browsing history to a directory. Directory sync is independent of search and crawl.

A standalone `mobster-directory` binary now implements the directory endpoints in source. It stores signed advertisements in SQLite, verifies them before publication, rejects key/endpoint collisions, omits expired entries, and serves bounded snapshot pagination. Publication is public but requires a valid node signature. Withdrawal uses `DELETE /v1/directory/peers/{node_id}` with a signed request binding the node ID, public key, timestamp and 32-byte nonce; the server checks listing ownership and rejects nonce replay. Publication and withdrawal are rate-limited per verified node identity with a bounded in-memory limiter. The server binds to loopback only by default and refuses non-loopback binding; public deployment still requires a separately configured TLS reverse proxy with IP/network-level rate limits, monitoring and abuse handling. A standalone service binary does not make a production directory available automatically.\n\nThe node also has an operator-invoked `peer-sync <https-directory-url> [data-dir]` client. It fetches at most 20 pages of 100 entries, caps each response at 1 MiB, refuses redirects, uses HTTPS without ambient proxies, validates the snapshot version/time, independently verifies each signed advertisement, and registers valid entries as candidates. Invalid entries are counted and skipped. Sync does not approve peers. The client currently syncs one explicitly supplied directory per invocation; there is no configured production directory, background schedule, ETag cache, or automatic sync.

## Operational reality
No production seed directory, verified public peer endpoint or contributor node is configured in this repository today. Do not add fabricated endpoints. A directory needs an independently operated HTTPS service and abuse controls; a node needs an always-on host, storage and bandwidth. Local development may use manually configured peers on a private test network. Production admission remains disabled until identity and transport tests pass.

## Implementation status and remaining order
1. Implemented in source: Ed25519 node identity persistence, signed advertisements, local candidate/trusted/unavailable/revoked registry, signed challenge-response, bounded signed search messages, challenge-before-query transport, trusted-peer fan-out and RRF fusion.
2. Added handler-level two-node integration coverage for signed advertisement registration, explicit approval, signed challenge-response, signed search response and replay rejection. This does not yet exercise the public HTTPS/DNS-pinned transport. Implemented in source: local CLI trust controls (`peer-import`, `peer-list`, `peer-approve`, `peer-revoke`), identity-based inbound request limits, and fail-closed unavailable-peer circuit breaking. Still required: IP/network-level limits, end-to-end multi-node tests for DNS rebinding/redirects/timeouts/partial outages, and independent compilation/test verification.
3. Still required before public binding: operational TLS deployment, abuse controls, rate budgets, observability, operator opt-in and review of the complete public attack surface.
4. Implemented in source: standalone loopback-only directory server, SQLite advertisement store, bounded snapshot pagination, signature-verified publication, signed owner withdrawal with nonce replay protection, and operator-invoked client sync. Still required: public TLS deployment, IP/network-level abuse controls, monitoring and reporting, publisher-side client command/signing helper, ETag/offline cache, multi-origin failure handling, automated tests, and independent compilation/test verification. No central directory is required for manually exchanged advertisements.

No public-network deployment or production-readiness claim is implied.