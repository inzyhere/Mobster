# Mobster engineering rules

Owner-approved implementation principles for the Android client, web client, discovery/search,
backend, workers and private operator app. These are design and release requirements, not evidence
that a feature is already deployed.

## One platform, one authoritative state

- Use the canonical Mobster integration branch as the sole permanent source of truth. Use short-lived reviewed PRs only when necessary; merge and remove them after verified delivery.
- Consolidate and archive useful history before deleting stale branches. Never delete unmerged work, active stacked PRs, release/rollback references or a deployment's active branch. Rename the canonical branch only after every CI, deployment and clone reference is accounted for; retain release tags and exact source provenance.
- Keep one authoritative production PostgreSQL database. Consumers and the private operator app use the same backend contracts through separate scoped authorization; no duplicate user database, divergent writable copies, or direct client database access.
- Preserve account identity, passkey relying party, signer/update compatibility, storage object identities and the existing native UI/players. Use additive, backward-compatible API and schema changes whenever possible.

## Fast by default

- Measure before optimizing; report p50/p95/p99 separately for cold/warm paths, request count/bytes, query count, cache hit ratio, queue age, player first frame/rebuffer, UI frame pacing and memory. Record device/network/sample count. Never claim production performance from mocked tests.
- Cache-first rendering where safe: preserve loaded content, scroll position and navigation state; refresh/revalidate in the background. Cold skeletons and bounded append indicators must not replace a usable cached screen. Provide explicit empty, offline, failure and retry states.
- Debounce live suggestions, cancel stale work, keep manual search immediate, and preserve global public discovery on eligible submitted searches even when local results exist. Do not replace broad search with a narrow cache or small publisher-only index.
- Use stable keyed lazy lists, size-aware image requests, bounded prefetch and immutable derivative identity; reserve dimensions to avoid layout shifts. Optimize WebP/static compression and image loading only when compatibility, processing cost and actual measurements support it.
- Paginate every unbounded list with stable scope-bound cursors where suitable. Batch N+1 data access and verify real query plans, indexes, locks and connection budgets on disposable/staging data. Avoid loading whole collections or large media into memory.
- Use bounded optional cache adapters (for example Valkey or Redis-compatible) only after auditing existing caches and actual memory/cost. Cache never grants authorization, replaces durable job state or leaks account-scoped/hidden/deleted content. Apply TTLs, versioned invalidation, eviction and graceful fallback.

## Consistent native user experience

- One persistent player for long videos, one for Shorts and one for music. Share lifecycle/ownership coordination at all entry points. Keep approved glass navigation and music mini-player UI; preserve play/pause, mini/fullscreen, gestures and orientation continuity.
- Use native design tokens, current custom icon pack, consistent typography, spacing, visual hierarchy, accessibility/touch targets and light/dark themes. Account for font scale, insets, RTL, reduced motion and screen sizes. No decorative clutter, redundant buttons, repeated titles, hard-coded persistent loaders or fabricated content.
- Use account-scoped optimistic UI with desired-state mutations, a durable outbox, idempotency and authoritative reconciliation. Rapid taps, retries, stale responses, offline/reconnect and multiple devices must not double-count or overwrite newer state. Do not use optimism to bypass security, privacy or publication checks.
- Run actual phone and low-network verification before claiming user experience is fixed. Treat automated test success, previews, generated marketing artwork and actual installed-device behavior as distinct forms of evidence.

## Secure and fair by default

- Use secure server-owned secret storage and least privilege. No confidential tokens, provider keys, OTP/factor seeds, private data or signed media grants in source, APK, public web, shared cache, logs, metrics or CI artifacts.
- Preserve passkeys and scoped session/refresh semantics. Where password login is actually supported, select and benchmark a strong versioned hash (prefer Argon2id as appropriate), plan safe rehash migration, and maintain abuse budgets and account recovery. Do not replace passwordless authentication without need.
- Enforce per-action/row/account authorization, privacy, moderation, RLS, restricted runtime/worker/admin roles, trusted routine search paths and secure cookies/origin/CSRF checks server-side. Separate operator audience, device proof and mandatory factors; protect the private operator repository, APK and key custody. No username-only admin authority or blanket grants.
- Validate and parameterize queries, allowlist dynamic SQL, protect against IDOR/SSRF, sanitize/limit uploads and prevent privilege escalation. Bound per-user/device/IP/provider/global requests and define safe degraded behavior, especially fail-closed for sensitive identity and admin decisions.
- Maintain authorized media access and owner deletion, retention and appeal paths. Do not expand public access via caches, analytics, logs, extraction or storage. Live streams are not permanently recorded; expired ephemeral content need not be recovered.
- Distinguish sample engagement and synthetic marketing/QA data from real usage. Never represent mockups, fictional comments or counters as actual user endorsements, or advertise staged capabilities as shipped.

## Zero-cost portable infrastructure and capacity

- The migration target is PostgreSQL on an authorized OCI/free/sponsored host, not a different SQL engine. Use portable ARM64-compatible, pinned deployment packaging, private networking, TLS ingress and independent runtime/migrator/operator privileges. Do not expose database/cache/worker/internal metrics ports to the internet.
- Verify actual free resource entitlements, capacity, idle/reclamation limits, network, storage and transfer budgets before provisioning or moving data. No paid or PAYG upgrades, hidden bills, quota circumvention, duplicate accounts/data, or unsupported "unlimited" promises. Metadata database capacity and large media storage/egress are different problems.
- Start with the existing modular backend and measured single-host footprint. Introduce optional Redis/Valkey, extra workers, load balancing, partitioning, replicas or horizontal scaling only after evidence and capacity justify them. Durable jobs, idempotency receipts, outbox and audit remain authoritative even if cache fails.
- Make heavy work asynchronous and bounded: deduplicated jobs, atomic leases/fencing, checkpoint/resume, cancellation, retries with jitter, dead-letter/expiry/recovery, resource budgets and status notifications. Keep one active writer/worker set during migration. Apply per-route timeout budgets, circuit breakers, bulkheads and bounded fallbacks without bypassing source permissions.

## Reliability, observability and release gates

- Keep structured redacted logs and bounded metrics. Add privacy-aware sampled tracing only with measurable value and affordable overhead. Never collect sensitive queries, private messages or identifiers in metrics/logging without legitimate, approved purpose. Alert on user-impacting SLOs rather than raw noise.
- Back up database, object references and search index state to approved encrypted recovery storage with defined retention. Test restore and role/ACL validity; establish realistic RPO/RTO. Synthetic restore is not proof of production backup. No unauthorized off-host copy.
- Before OCI cutover: verify source quota, complete consistent encrypted export/restore with schema/roles/RLS/object checks, freeze old writes/jobs, verify target read-only, then controlled origin switch and explicit go/no-go. Never leave two writable copies. After new writes, rollback requires reconciliation/reverse migration rather than routing to stale data.
- Merge small verified increments; inspect exact branch/head/tree, backend disposable PostgreSQL tests, Android JVM/Robolectric, real compatibility/ACL tests, lint and relevant web/worker/restore checks. Test failure paths and account boundaries. Never hide errors by skipping required checks or weakening permissions.
- Keep migrations safe, additive and reviewed; publish only an authorized combined signed unencrypted APK after gates, with source/signature/checksum and an honest distinction between shipped changes and pending backend/physical-device verification. Do not rebuild APK for independent backend/web-only changes. No production deployment/feature activation merely because source merged. Use feature flags and compatible rollback; automatic app rollback is not automatic destructive database rollback.
- Report remaining blockers, quotas and measurements honestly. A stable beta can be released with explicitly described limited quality/coverage, but not with unresolved safety, privacy, critical auth or data integrity problems.
