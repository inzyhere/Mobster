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

## P1b: additive follow-request seek cursor

The existing request inbox already has the recipient / descending creation
time / ascending requester index (migration 108). No duplicate index or
migration is needed. The next source increment offers a signed, account- and
route-bound `fi2.` cursor when an updated Android client requests
`cursorVersion=2` and the server flag `MOBSTER_FOLLOW_INBOX_SEEK_ENABLED=true`.
Old clients and old in-progress offset pages retain the legacy format. Prior
v2 continuations remain readable through issuance rollback until their
15-minute expiry. Both formats still apply the current account status,
recipient, blocks and avatar rules; a token never grants access.

The first page uses the database statement clock as its cutoff. Subsequent
pages use a strict timestamp/UUID boundary, fixed original cutoff and limit
plus one, with no OFFSET. The payload is bounded, HMAC-authenticated with
route and viewer binding, fixed order/version, exact expiry and UUID format.
No credentials or raw private media in the token. This is a traversal
boundary, not a frozen snapshot: removed/blocked rows must vanish and new
rows are visible on a fresh traversal rather than inserted ahead of its
anchor. Old-client offset issuance remains available behind the prior path.
The existing screen already resets to first page on Retry.

Tests: fixed tie order, first/next boundary and count, cutoff after later
insert, deletion, block revocation, cross-account and malformed/expired/
oversized tokens, duplicate fields and invalid limit. Compare legacy cursor
behavior and retain existing projection security tests. Run disposable
PostgreSQL HTTP and Android CI before any promotion; no live switch changed.

## P1c: preserve warm native Home state after long scrolling

The current branch already has a normalized Room metadata store, scoped
navigation ViewModel, public-only native disk projection, bounded selection,
TTL, and account/session-generation guards. Do not duplicate those systems.
One concrete remaining discontinuity: the native Home navigation snapshot was
cleared altogether as soon as its accumulated rows exceeded 200. Returning to
Home lost warm native rows and unnecessarily started another first-page request.

Keep a bounded (200-row) visible window in the existing account-scoped holder.
Retain the forward continuation only if the fetched tail remains in that window;
otherwise restore the warm rows and use existing first-page revalidation. Drop
duplicate page payload from the in-memory continuation. Existing freshness,
publication/content revision checks, disk privacy projection, rank, player and
UI contracts are unchanged. This is a source-level regression fix, not a claim
of measured device latency. Test long/short/empty windows, visible anchor and
continuation safety, and require Android CI. No schema or production setting.

## P1d: autocomplete admission and cancellation

The web search wrapper already uses a 260 ms debounce, AbortController,
request-generation/visibility checks and an immediate explicit form submit.
Android uses a 450 ms cancellable effect and an immediate `runSearch` on
submit; the local-index suggestion path does not dispatch global discovery.
Do not add a second debounce or change explicit submitted search coverage.
Android's effect previously depended on the entire local history and title
cache even for network-only suggestions: unrelated updates restarted the
same request. Scope dependencies to the local-hint branch, keep equivalent
whitespace-only draft edits stable, and bind asynchronous acceptance to tab,
query, account, session generation, submission and search generation. Preserve
the existing private-prefix guard and all search result/submit behavior.
Tests cover local vs remote dependencies, equivalent draft edits, stale tab,
generation and submission. Actual Android CI required; no latency claim.

## P1e.1: bound speculative artwork transfer

The shared Coil loader already has bounded memory/disk caches, a cache-policy
interceptor, target sizes, lazy feeds, and sequential cancellable prefetch.
The lookahead's URL gate previously admitted signed/private URLs whose cache
policies disable reuse. Skip those speculative requests, including query or
fragment-bearing URLs (no restriction on normal visible image loading), and
skip speculative artwork under Android low-RAM/low-memory or power-save
conditions. Preserve existing metered-network and playback-pressure gates.
No new cache, no transformation of original uploads, no layout/player change.
Add regression checks for public unsuffixed URLs, private paths, signed and
encoded query parameters; validate Android CI before deployment.

The Codex synthetic 640x360 fixture reports WebP 10,412 vs JPEG 19,831
bytes (47.5% reduction) but 23.293 vs 0.973 ms median encode on x86.
That is not an ARM or production measurement. Implement derivative trials
separately from original uploads with source ACL/expiry and immutable IDs.
Existing thumbnail and draft JPEG contracts remain intact. Likewise test
negotiated static compression at one serving layer only, preserving actual
validators, byte ranges, and auth no-store semantics; no blanket compression.

## P1e.2: opt-in candidate codec foundation (not served yet)

`backend/mobster/photo_derivative.py` is a pure candidate encoder for an
already-authorized static JPEG/PNG/WebP, with 128/320/640/960 slots, no
upscaling, exact bounded MIME/pixels/bytes, EXIF orientation, metadata strip,
source/variant SHA-256 and transform version. It preserves alpha/PNG losslessly,
requires a decoded PSNR floor for lossy JPEG conversion, rejects animated or
color-managed inputs and returns no candidate unless the output is at least
20% smaller. Original source bytes are never mutated. No network, DB, upload,
publication, serving or worker wiring. This intentionally does not replace
existing JPEG posters or introduce uncharged variant storage.

Local tests on Pillow 13.0.0 with WebP support: three passed (source-bound
hash/size/MIME, alpha and rotation, animation/corruption/tiny fallback).
A synthetic 30-image 1280x720 rectangle fixture (seed 384, 10 each JPEG,
PNG and RGBA PNG; 640-pixel candidate slot) gave 10/10 JPEG candidates,
median 87.4% whole-source savings at 92.5 ms median encode+validation.
PNG/RGBA had 0/10 accepted candidates, 249.8/249.6 ms median. These savings
include resizing and are not an equal-size codec comparison, not real photo
quality or ARM evidence. Existing runtime pins Pillow <13, so real CI with
its pinned dependency is required. Do not automatically generate derivatives:
next require representative authorized images, target device/ARM evidence,
separate versioned derivative manifest with quota/ACL/deletion inheritance,
verified source identity and JPEG/PNG fallback before actual serving. No paid
infrastructure or production write while quota exhausted.

Pinned CI for P1e.2: Pillow 12.3.0 installed; all three named derivative
tests passed, and canonical Android and backend jobs succeeded in
run 52776556691. This does not activate derivative serving.

## P1e.3: public static compression, staged (not deployed)

`web/tools/public-static-compression.mjs` builds deterministic, independently
staged Brotli quality 4 and gzip level 6 representations for six explicitly
reviewed first-party CSS/JS/SVG source paths. No arbitrary path input or
dynamic HTML/API/media/Range/auth response compression.
Assets below 1 KiB are left alone; each source is bounded to 2 MiB,
and only round-trip-identical variants at least 10% smaller are retained.
The manifest binds asset path, original and variant SHA-256, exact lengths,
content types and representation-specific strong ETags. Originals remain
unchanged. No committed binaries or runtime codec dependency.

Run `node web/tools/public-static-compression.mjs /tmp/new-unique-stage`
with a nonexistent output directory outside the web tree. A reference
response function negotiates explicit quality values, wildcard and identity,
returns 406 when no representation is acceptable, emits Vary and distinct
ETags, supports HEAD and matched If-None-Match 304, and declines requests
with Range, authentication, cookies or other conditional headers so they
stay on the existing origin. An actual local loopback HTTP test checks
decompression, variants, validators, HEAD, exclusions and 406. The reference
function is not a new production server or a change to existing PHP routes.
The canonical CI now includes the three new tests.

Measured on the exact reviewed repository asset bytes, 41,244 identity bytes
became 14,037 with Brotli candidates (66.0% fewer) and 13,842 with gzip
candidates (66.4% fewer), including the unchanged 200-byte SVG.
Gzip was slightly smaller at these settings; these are transferred bytes
before headers, not end-user latency. Nine local Node tests passed.

Deployment gate: inspect actual Hostinger/Cloudflare/OCI compression settings
and live uncached headers first. If a CDN already negotiates compression
correctly, use that layer instead of deploying sidecars. Otherwise map only
the six verified static resources (including explicit version query handling
on the search host) to matching manifest bytes outside public sidecar paths
in an adapter that owns representation selection and ETags. Do not use the
reference response function as a blanket PHP/request proxy. Validate HTTPS
GET/HEAD/304/identity/q=0/Range, original decoded hashes, Vary and no double
encoding on each relevant host; check auth and POST are untouched. Roll back
by removing only the static adapter and retaining original files. No hosting,
CDN configuration, API behavior, paid resources or APK change in this stage.

Actual P1e.3 canonical run 52782149675 succeeded: 1,714 backend tests
(1 optional skip), all nine Node tests including the three compression
checks, and Android compile/JVM/lint. Production compression is unverified.

## P2a.1: prevent private-follow receipts from blocking durable social sync

The existing Room social outbox persists explicit desired-state mutations
under an authenticated account/session binding. Migration 106 already
deduplicates writes with a UUID and an atomic receipt; no new queue, table,
notification system or idempotency namespace is needed. The existing
Android validator compared requested `following=true` to server
`following=false`, so a legitimate private follow request
(`relationshipState=requested`) failed validation. The queued row was never
deleted; the strict FIFO stopped later social work and kept retrying it.
A response lost before approval or cancellation could also replay stale
following/count values and indefinitely retain the row.

Accept the exact target and boolean state for both an approved follow and
a pending request, without inventing approved access. A matching private
follow receipt replay now reads the authorized current pair in a single
PostgreSQL statement, filters inactive/blocked pending requests, omits
historical follower counts, and adds boolean `receiptReplayed=true` to
distinguish acknowledged old intent from current relationship state. The
stored receipt is not modified and its handler is not re-executed. A newer
request, unfollow, approval, decline or block is never undone by the old
receipt. Android validates the current replay shape, permits the matching
row to drain, and clears stale header count/validator for revalidation.
Ordinary responses and privacy-disabled receipt behavior remain unchanged.
No new optimistic claims, no schema, no change to offline preferences, and
no production flags enabled. Existing old APKs require the updated client
before enabling this receipt capability.

Three isolated Python projection tests pass locally. Full stored-receipt
HTTP/PG approval, pending, cancellation, conflict and block regression and
Android receipt validation/merge tests are added for canonical CI. This is
not a physical process-death, concurrent-device, network or production test;
the complete optimistic UI/revision, durable observer and rollout gates remain.

Actual P2a.1 canonical run 52787813344: 1,718 backend tests, one optional skip;
the real PostgreSQL/WSGI receipt regression and all three isolated projection
tests passed. All nine Node tests passed. Android first attempt was blocked by
a Maven 429 dependency response; the same-source retry 163408957880 completed
release Kotlin compile, JVM tests and lint successfully. No dependency or test
was weakened. No production rollout.

## P2a.2: fence realtime revisions and snapshots by exact authentication session

The socket previously observed only account-ID changes. Accepting a new
authentication session for the same account increments the existing
`MobsterSession.sessionGeneration` without changing its account ID. This
could leave the old connection and replay cursor in use. The same foreground
lease set also let reconciliation return without restarting. Fix the
existing socket/cursor, not a second realtime transport: observe both values,
reset the cursor and view and cancel/reconnect when either changes;
foreground lease churn and normal access-token rotation retain the same
authenticated generation. Every frame/current connection check rejects a
replaced session. The view carries its generation, and the existing
reaction/discussion/chat/Pulse snapshot consumers and revision helpers check
the exact account and generation before applying the view. No extra polling,
backend calls per card, storage changes or wire protocol changes.

Add tests for same-account new authentication generation, unchanged generation,
cross-account/sign-out cursor reset, and view matching. This is a source
regression scope, not proof that every UI cache or native socket has been
exercised across Android process death. Canonical run 52798239377 passed
both Android release compile/JVM/lint (job 163428749622) and backend
with isolated PostgreSQL 16 (job 163428748976). No device or live rollout.

## P2a.3: immediate in-flight feed reaction display, without false commits

A shared native post card previously waited for the network before updating
the selected Like state and count. Keep the existing explicit desired-state
mutation and authoritative outbox/library receipt. Derive only a local
in-flight selected-state/count overlay from the last confirmed data. An
unknown count stays unknown; a known count changes by at most one, saturates
at the valid bounds, and is not incremented twice when a matching receipt
arrives during the pending action. Concurrent clicks remain serialized by
the existing busy guard. Commit replaces the confirmed row from the actual
response; failure, expiry/cancellation or durable queued (not committed) result
clears the overlay, not the confirmed row. The existing queued toast remains.
No persisted optimistic counter, fabricated notification, or new backend write.

The same card is reused for multiple native surfaces; do not claim every
distinct player, reply and follow UI is now optimistic. Scope in-flight state
and library/outbox receipt observation to the exact account/auth generation.
An incomplete unrelated receipt cannot partially mutate the displayed
reaction. Existing player layout, routes and music mini-player are preserved.
Add pure tests for like/dislike/undo, repeated receipt, unknown and boundary
counts and unsupported actions. Canonical run 52803580997 passed Android
release compile/JVM/lint (job 163447031242) and isolated PostgreSQL backend
(job 163447031819). Physical network/reconnect verification remains required.

## P2b.1: bounded route response-header latency histograms (staged)

Measure successful WSGI start_response execution once, from entry to headers,
including lazy iterables. This is not full transfer, client playback latency,
or proof of production performance. Exact static allowlist for feed/search,
profile/library and key social actions only; exclude dynamic paths, auth,
operator, media delivery, maintenance, health and readiness. Labels are static
route, method allowlist and status family; no URLs, query, request headers,
account IDs, IPs, payload, or individual timings. No DB, network, cache or
additional worker thread. One histogram per bounded label combination per
process, fixed buckets through 60s plus overflow; threshold p95 uses ceil(0.95n),
null means above 60s. Merge compatible histograms, never average percentiles.
Windows rotate on next measured response after 60 seconds; idle/terminated
workers may leave an unreported final window, windows are not aligned across
workers. Existing Gunicorn info logger receives aggregate lines; verify
retention, volume, and redaction in actual hosting before enabling. Disabled by
default (MOBSTER_ROUTE_LATENCY_ENABLED); no production activation. No request
or exception behavior changes. Five local focused tests passed (histogram,
privacy, lazy WSGI/close/callback semantics, fail-open and concurrency), syntax
compiled. Canonical run 52808743032 passed Android release compile/JVM/lint
(job 163464705790) and isolated PostgreSQL backend (job 163464706315).
Real production measurement remains required.

## P2b.2: optional dependency admission and circuit pilot

Audit: search already allocates bounded provider slots, deadlines, lookup
cooldowns and DB-local statement timeouts. DB factory has a connection timeout
and staged pool checkout bounds. S3 transfer, transactional mail/SMS and
provider HTTP adapters use socket/connect/read bounds, which are not total
wall-clock deadlines; changing long media transfers or ambiguous sends
globally would risk corrupting uploads or duplicating OTPs. No new global
retry or service-wide circuit. Instead pilot a bounded process-local circuit
for existing optional server-side GIFS.so read operations only, flag
MOBSTER_GIFS_SO_CIRCUIT_ENABLED=1 (off by default). Three consecutive completed
provider read failures open for 30s; maximum four real concurrent calls; one
half-open probe and generation-fenced old completions. A successful read or
normal missing item resets the streak. Saturated/open requests use the
existing unavailable response; no additional retry, provider failover,
thread, quota allowance, DB or paid dependency. Existing validation, timeout,
authorization and KLIPY direct-client behavior remain intact. This is not
a global quota or distributed circuit and does not resolve connection stalls
beyond existing transport timeouts. Seven synthetic focused tests pass; no
real provider call. Canonical run 52814003160 passed Android release compile/
JVM/lint (job 163482678044) and isolated PostgreSQL backend (job 163482677539).
Operational verification remains required.

## P2b.3: allowlisted structured API failure logging (staged)

The main FeedHttpApi unexpected exception handler previously logged raw request
paths and exception tracebacks. These can expose profile IDs, credentials or
other sensitive provider/database exception text. Replace that one diagnostic
event with a fixed JSON schema: server-generated UUID4 correlation ID (also
in existing 503 response), allowlisted method, exact static route or fixed
profile route template or "other", and bounded database checkout/timeout/
database/I/O/unexpected category. No arbitrary exception types, raw exception,
traceback, query, headers or raw dynamic paths. Log-sink failure does not
interrupt cleanup or the existing retryable response. This is not a full
hosting/access-log redaction audit or distributed tracing. Three pure tests
passed locally and source syntax compiled. New WSGI regression exercises
profile failure, 503, requestId correlation, rollback/close and safe log;
local execution blocked by missing argon2 dependency. Canonical run 52819242458
passed Android release compile/JVM/lint (job 163500448027) and isolated
PostgreSQL backend (job 163500447479), including HTTP regression. No live
configuration or deployment.

## P2c: external cache decision and measurement gate

Existing valkey==6.1.1 is a SearXNG dependency, not an application cache.
The public /topics route is a possible pilot: stable public taxonomy, one
bounded SELECT, no user-specific fields. Most expensive media and feed reads
depend on current permission, grants, revisions or global discovery and must
not be blindly cached. A generic cache middleware would risk storing signed
URLs or stale private data. Use the existing local-first Android caches and
indexed queries first. No production repeat-read baseline is available while
Neon transfer quota is exhausted, and OCI is not provisioned. No new paid
Redis, extra DB, network endpoint, or live cache dependency. Revisit a
private, memory-capped Valkey pilot on OCI only with actual query repetition,
hit-rate, p95, memory and outage comparison; verify TTL, invalidation and
security on real infrastructure before activation. PostgreSQL remains
authoritative for permissions, quota, writes, jobs, cache invalidation and
session state. This gate is not a claim that Redis is already integrated.

## P3a: close one existing rate-limit uncovered failure branch (staged)

The established GET /community/comment-gifs/search and /item routes already
have per-IP budgets, but the generic limiter exception branch still dispatched
them when a database failure was not a pool exhaustion. An optional external
provider call must not run unmetered during a limiter outage. Fail closed with
503, no-store, retry-after and existing comment_gif_unavailable code for those
two exact GET routes. Existing 429 and bounded-pool behavior remain the same;
no new per-provider quota or provider access, no change to client-config,
direct KLIPY, recent references or normal allowed calls. Three new focused tests and 14 existing privileged/
transaction rate-limit tests passed locally; syntax compiled.
Canonical CI still required. This is not a blanket fix for every legacy
fail-open policy: audit each remaining route and trusted proxy configuration
before removing fallback behavior from unrelated DB-backed social writes.

## P3b: enforce host-only web session cookie configuration (staged)

Existing password auth already uses pinned Argon2id (time 3, memory 64 MiB,
parallelism 4, 32-byte output/16-byte salt), dummy verification and successful
rehash; PostgreSQL account tests assert the Argon2id prefix. Do not introduce
a new password scheme or change passkey/TOTP flows. Backend keys remain
server environment credentials; documented KLIPY client app capability is
not the server secret. Admin source includes restricted runtime roles and
RLS/routine checks, but live migration and deployment gates remain pending.
Existing SQL uses bound values; dynamic fragments require targeted review,
not a blanket SQL injection claim.

The PHP same-origin web session already specifies Secure/HttpOnly/SameSite=Lax,
strict mode, cookie-only and session-ID rotation, but the shared hosting
session.cookie_domain default was not explicitly cleared. Enforce empty
Domain, Path=/, cookie-only configuration, strict mode, no URL session IDs,
no-cache and __Host- name; check effective settings before start and refuse
a mismatched already-active session. Delete cookie with the same host-only
scope. Preserve login, origin checks, refresh, logout and Android paths.
Fixture deliberately changes inherited domain and cookie settings, rejects a
foreign active session and checks effective policy. Local PHP runtime absent:
do not claim syntax/test pass; canonical PHP CLI verification is required.
After merge and before real web rollout verify Hostinger effective PHP
settings, HTTPS Set-Cookie, browser storage and real login/logout.

Reference: PHP session configuration and cookie parameter documentation
(https://www.php.net/manual/en/session.configuration.php,
https://www.php.net/manual/en/function.session-set-cookie-params.php);
browser prefix requirements:
https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie.

Prior P3a verification: canonical commit 9084e699015b4023932406a56ec8a3a4935243c2, CI
https://github.com/inzyhere/Mobster/actions/runs/52824453832 (backend and
Android both successful, including PostgreSQL and PHP web auth checks).

P3b canonical verification: 106c6629548a49dcb6a1861f0f47dab38e332c0f
([CI 52829472799](https://github.com/inzyhere/Mobster/actions/runs/52829472799)):
backend, PHP account/factor and Android all passed. No live web deployment.

P3 targeted SQL inspection: dynamic direct execute/executemany expressions
include fixed query fragments and generated placeholder counts. Reviewed
passkey ticket allowlist, relationship column pairs, operator dashboard
filters, video index source and concept/hashtag/CJK placeholder generation,
semantic source selection, media delivery batched typed placeholders and
role/identifier composition. Values stay bound in these reviewed paths.
No confirmed injection in that scope; not an exhaustive audit.

## P4a encrypted portable database backup (source candidate)

Reuse existing PostgreSQL 18 real restore rehearsal; stream pg_dump into
age (offline recipient), require mounted private destination, non-overlap
and bounded pipeline, atomic ciphertext + checksum publication; no plaintext
host dump, automatic deletion, cloud provisioning or timer enabled.
See deploy/selfhost/POSTGRESQL.md. CI must exercise actual encryption,
failure/no-mount gates and restored restricted runtime. Real OCI capacity,
independent free backup mount and recovery identity remain prerequisites.

P4a encrypted PostgreSQL real PR rehearsal:
[52834780787](https://github.com/inzyhere/Mobster/actions/runs/52834780787)
passed all steps including missing-source/no-mount gates, ciphertext
checksum, actual age encryption/decryption and PG18 restored role/privacy/
Unicode/NOTIFY. Canonical merge c397acd65c0fa9c7def2be3fb4465c453a4b8984;
[Canonical CI 52839198138](https://github.com/inzyhere/Mobster/actions/runs/52839198138)
also passed actual encrypted restore. No real backups scheduled.

## P4b portable readiness and safe rollback boundary (verified source)

The startup preflight already rejects an unrestricted runtime, but /ready
previously reported ready even when restrictedRuntime was false. The portable
overlay explicitly opts into requiring that dependency; keep Render behavior
and process /health unchanged. Five pure policy tests cover strict role drift,
legacy compatibility, each existing dependency failure and non-boolean input.
Python syntax and five policy tests passed locally. Canonical merge
b6d4957d75036e1cada61e7f9347b006134ccb8a; portable PostgreSQL 18 CI
[52844174087](https://github.com/inzyhere/Mobster/actions/runs/52844174087)
passed. Canonical [52844174072](https://github.com/inzyhere/Mobster/actions/runs/52844174072)
backend/PHP and Android release compile, JVM tests and lint passed. The
first Android attempt failed before compile resolving the pinned KSP 2.3.16
plugin; the retry succeeded without source or dependency changes (Android
job 163601240237, backend job 163601242618). No APK was packaged.
No new polling or network calls, and no live rollout. The documented writer
boundary refuses automatic database rollback after admitted writes or unknown
writer state; isolated candidate rejection and same-DB compatible image
rollback are distinct. Real ingress/queue fencing and OCI capacity gates remain.

## P4c capacity, queue and tracing decision

The portable overlay sets one Gunicorn worker/four threads, a bounded
six-connection runtime pool and PostgreSQL max_connections=40. The search
container shares API networking and uses a persistent index. Upload work
is a separate opt-in worker; existing PostgreSQL outboxes, claim leases
and SELECT FOR UPDATE SKIP LOCKED cover uploads, notifications, thumbnails,
crawl jobs and other durable work. Preserve those ownership/lease contracts.
A second API process must not silently multiply pool capacity, search
maintenance loops, notification drains or worker throughput. No shared
filesystem or in-memory cache may become authoritative social state.

Start with the reviewed single-host deployment and measure actual host
CPU/RAM, swap, disk/WAL, peak pool use, request latency/error rates, queue
oldest-age and media bandwidth using synthetic load on an isolated host.
Keep the documented OCI no-paid-upgrade constraint. Set hard cgroup limits
and worker concurrency only after real ARM64 builds and peak scanner/search
measurements show safe headroom. Do not activate a scheduler, Redis,
extra instances, sharding or load balancer based on assumed workload.
If sustained saturation warrants horizontal service replicas, first
separate search availability/loopback topology, budget total DB connections
across processes and verify session/realtime/idempotent-write behavior.
Store authoritative session/social state in PostgreSQL and preserve the
existing signing-key scope. No duplicate independent writer.

The implemented route-header histogram and structured request ID/error logs
are lightweight local diagnostics, not full distributed OpenTelemetry.
A privacy-reviewed, bounded sampled SDK/collector and retention budget
require actual measured cross-service diagnostic need. Never export auth,
URLs with queries, private account identifiers or signed media links, and
do not provision a paid collector. This phase leaves those deployment-only
decisions explicit rather than presenting inactive code as live scale.

## P5 repository consolidation

See docs/MOBSTER_BRANCH_CONSOLIDATION_20261230.md for the branch inventory,
direct comparisons and active dependency references. 416 refs at #406,
187 reachable tips in a bounded pinned walk, 229 not proven. Existing
workflow dependencies and diverged integration history prohibit blind
deletion. No refs deleted; canonical protected/default branch remains.

## Source verification closeout (30 December 2026 UTC)

P1 through P4 verified source candidates and P5 branch audit are documented
above. No performance rollout, paid resource, production data migration or
new signed APK was performed by this execution. OCI provisioning, independent
backup storage and real quota recovery must precede live capacity/restore
validation, optional cache activation, ingress cutover and owner enrollment.
Keep the existing source and release gates; do not infer measured production
latency, reliability or scale from isolated CI.
