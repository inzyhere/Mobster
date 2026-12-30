# Mobster Oracle-aware performance execution register

30 December 2026. Owner-provided inputs: nine-page Gemini audit and 157-page
Codex technical audit. The latter is the pinned source inventory and evidence
register; the shorter report supplies the shared architecture, resource
budget and product-level checklist. Neither report is itself a deployment.

## Decisions

- Preserve the native UI and recent Clear Glass V3 assets; one persistent
  video, Shorts and music player respectively. Never change the music
  mini-player merely to optimize a different screen.
- Preserve one authoritative PostgreSQL database (planned OCI ARM64 PostgreSQL
  18, not an Oracle Database rewrite), same IDs, RLS, passkeys, migration
  ledger, scoped runtime/migrator/operator roles and recovery data.
- No new paid service, account or plan. Capacity, storage, transfer and API
  quotas must be verified. An estimate or synthetic benchmark is not a
  production result. OCI provisioning, independent encrypted backup, restore,
  quota headroom and live migration are not complete.
- Incremental changes with documented baseline, compatibility, negative
  authorization cases, real PostgreSQL tests, Android checks when applicable,
  reversible admission and measured rollback. No speculative sharding,
  multi-region replicas, paid load balancers or heavyweight telemetry stack.
- Keep canonical branch intact during the Admin verification chain. A single
  permanent default branch is the goal; retire refs only after proving
  ancestry/unique commits, open PR dependencies, CI/deploy ref usage, backups,
  and release tag provenance. Do not delete or rename active refs.

## Dependency order

| Stage | Scope | Gate |
|---|---|---|
| P0 | Finish Admin source CI and engineering rules; verify exact latest base, quota headroom, restricted roles and OCI portability | No production activation before verified live prerequisites |
| P1a | Query counts and measured follow inbox fan-out; bounded projection, no new DDL | Same response, order, legacy cursor, private selected avatar gate and both block directions |
| P1b | Add opt-in signed seek cursor for follow requests, dual-read legacy window; audit other pagination and N+1 routes | Cases at deep pages, ties, mutations and cross-account tampering |
| P1c | Local-first scoped feed/profile/search snapshots, stable anchors, lazy images, size-appropriate thumbnails and skeletons only on cold loads | No private cache leaks, no repeated player instance, navigation retention, reduced-motion and offline tests |
| P1d | Verify debounce/cancellation, distinct input and immediate submitted global discovery | No stale completion, manual query never delayed, provider and ranking contract retained |
| P1e | Derivative WebP for supported photos; original media and GIFs retained; selective JSON/static Brotli/gzip at one serving layer | Real byte/CPU/device metrics, Vary, ETag, range and MIME correctness |
| P2a | Desired-state optimistic changes, monotonic revisions, idempotency, dense outbox and worker leases | Two device/restart/lost acknowledgement parity, no duplicate effects |
| P2b | Bound provider deadlines, retries, circuit breakers, request coalescing; structured redacted logs and sampled timing | Partial results, no hanging UI, no identity data in telemetry, route p95 |
| P2c | Optional local private Valkey only after repeat-read pressure; no canonical state or private media in cache | Measured RAM/CPU and eviction cap, bypass outage, no charge |
| P3 | Argon2id only where password credentials actually exist; server-owned keys, secure cookies, RBAC and injection/rate-limit audit; verify existing passkey/TOTP | Existing auth and old clients intact; deny invalid proof and elevated access |
| P4 | Stateless service, resource caps, durable PG queues, encrypted independent backups, restore/rollback exercise; minimal tracing only as justified | Exact ARM64 images, verified free OCI, load evidence before new instances |
| P5 | Stage one active writer, verify authoritative data and privacy; branch cleanup plan, exact release and device testing | No blind rollback after accepted writes; no destructive ref shortcuts |

## P1a: bounded follow-request avatar projection

Research measured the existing follow request handler at 1, 20 and 50
displayed rows: 2, 21 and 51 statements respectively (one page read plus one
avatar lookup per displayed requester). The diagnostic two-read projection
is not a production speed claim. This change chooses a single correlated
scalar projection under the same statement snapshot, shared avatar lookup join
and existing eligibility predicate. The profile avatar table's account ID
primary key makes at most one result per requester. Preserve legacy signed
offset cursor, page size, requester filtering, order, null/avatar IDs,
hidden usernames and display-name fallback.

The source change is gated by the server setting
`MOBSTER_FOLLOW_INBOX_BATCH_ENABLED=true` (default off until actual
PostgreSQL parity and controlled measurement). No DDL, storage, response shape,
auth permission or API client change. Existing avatar media permission checks
still apply. No separate cache. New unit tests verify one projection execute,
50 exact legacy mapper calls, nulls, hidden usernames, cursor continuation
and default-off. Disposable PostgreSQL tests verify 1/20/50-page parity,
selected private profile avatar and wrong-owner pointers under real RLS,
both block directions and second-page cursor. Require these tests to pass
before source promotion; measure populated page performance before rollout.
Switch off to restore legacy path if any parity or performance gate fails.
