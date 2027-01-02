# Oracle-aware performance continuation — 2 January 2027

## Recovery verification baseline

Recovery candidate `64ac003849fdbae1378f13eb8fdbdb7003900dfc`
was verified in isolated CI: 163 Android JVM tests, zero release lint errors,
1,176 backend tests passed (one skipped), browser/session/passkey/authenticator
and synthetic live checks passed; PostgreSQL 18 migration, restricted ACL,
encrypted backup and synthetic restore passed. All 80 paths from the requested
72-hour window were byte-identical at that checkpoint. The candidate includes
required intervening safety and compatibility dependencies; it is not a
byte-identical full December 14 tree. No live Oracle migration or APK was
performed at this checkpoint.

The continuation applies separate, targeted performance changes after that
recovery checkpoint. It must preserve the restored visual design, current
authorization/rights protections and existing APIs. Keep production settings
unchanged until measured infrastructure readiness and release verification.

## P2c. Public topic cache

The public taxonomy `GET /v1/topics` reads a fixed projection of
`content_topic` with three public fields and at most 100 entries. This is
the only eligible server cache key. Valid bearer checks still run before
cache lookup; invalid credentials, other methods, other routes and nonempty
queries do not use this cache. HTTP responses retain `Cache-Control: no-store`.
On misses the original database path executes; data is stored only after
commit. Other feed, search, account, permission, media, upload, signed URL,
credential, job and session data are never cached by this module.

The application cache is disabled by default. When opted in, the fixed local
service is accessed with a four-connection bounded pool, 75ms socket and
connection timeouts, zero retries, and a short circuit-breaker cooldown.
One key, at most 64KiB, signed with a domain-separated server secret; both
a 60-second Valkey TTL and a 60-second signed age limit apply. Bad or oversized
values, invalid signatures and cache outages fall back to the DB. A private
container has a 16MiB cache memory cap, 64MiB container limit, allkeys-LRU,
no persistence or public port, a restricted GET/SET/PING ACL and its own
internal network. The optional overlay provisions nothing outside the host.

### Isolated first, then measured admission on the actual host

Use the existing stock PostgreSQL 18 OCI self-host overlay. Before enabling
the extra overlay on a real host, verify free capacity/limits and an
independently stored encrypted DB backup. Create the private operator secret
directory outside the repo with mode 0700. Generate a new 32-byte random
hex password and corresponding ACL file, e.g.:

```sh
umask 077
mkdir -m 700 /path/to/private-topic-cache
openssl rand -hex 32 > /path/to/private-topic-cache/password
{
  echo 'user default off'
  printf 'user mobster on >%s ~mobster:public:topics:v1 +get +set +ping\n' \
    "$(cat /path/to/private-topic-cache/password)"
} > /path/to/private-topic-cache/acl
chmod 0444 /path/to/private-topic-cache/{password,acl}
```

The parent directory must remain private; the read-only container secret
mounts must be readable by their unprivileged service users. Do not commit,
log or pass the values in command arguments. Set the two exported file paths
`MOBSTER_TOPIC_CACHE_PASSWORD_FILE` and `MOBSTER_TOPIC_CACHE_ACL_FILE`,
then validate with the existing compose overlays plus
`deploy/selfhost/compose.topic-cache.yaml` using `docker compose config --quiet`.
The overlay is optional and does not require actual hosting for source tests.

The source verification workflow runs a loopback-only disposable Valkey
container, tests signed round-trip, ACL denial, Unicode, real expiry and
stopped-container fallback, and tears it down. Unit checks additionally
verify disabled-by-default, no caching of private/oversized values, actual
TTL issuance, validation, and HTTP bearer/method/route compatibility.

Do not infer production speed improvement from the tests. On the actual OCI
host compare repeated-request SQL count, p95 header latency (now includes
`/v1/topics`), cache hit rate, CPU/RAM and timeout/outage impact with the
cache off/on. No meaningful net benefit means omit the optional overlay;
never cache authenticated data or broaden this key without a separate
authorization and freshness audit. To roll back, omit the optional overlay
on the next compatible service deployment; PostgreSQL remains authoritative.

References: [Valkey eviction](https://valkey.io/topics/lru-cache/),
[Valkey Python connections](https://valkey-py.readthedocs.io/en/stable/connections.html),
[official Valkey container](https://hub.docker.com/r/valkey/valkey).

## P1e. Existing static compression verified live

Read-only HTTPS checks on 2 January 2027 tested the actual public app
JavaScript, CSS and search assets with separate identity, Brotli and gzip
requests, then decoded each compressed response and compared the exact
uncompressed bytes. All five tested URLs returned 200 and byte-equal content.
The compressed responses advertise `Vary: Accept-Encoding`.

| First-party resource | Identity bytes | Brotli bytes | Gzip bytes |
|---|---:|---:|---:|
| mobster.online/assets/app.js | 13,887 | 4,159 | 4,436 |
| mobster.online/assets/styles.css | 7,737 | 2,240 | 2,486 |
| m.mobster.online/assets/app.js | 13,887 | 4,159 | 4,436 |
| search.mobster.online/search.js | 13,242 | 3,883 | 4,165 |
| search.mobster.online/search.css | 4,507 | 1,616 | 1,779 |

Do not add an extra compression layer to these hosts: the existing serving
layer already provides the desired representation. This verifies actual
transfer sizes and integrity for these public files, not live API latency
or all conditional/Range behavior. No hosting settings were changed.

## P1e. First real WebP delivery path

The optional `MOBSTER_PUBLIC_THUMBNAIL_WEBP_ENABLED=true` enables negotiated
WebP for already-normalized, public custom catalogue video/audio artwork.
The original 48KiB-bounded JPEG remains unchanged. The endpoint retains
its current live privacy, moderation, rights, owner, storage, deletion and
publication gates and no-store response, with Vary: Accept when enabled.
The converter runs while the existing owner share lock is held.

The representation is generated only for explicit acceptable WebP requests;
the candidate must meet the existing verified encoder's source identity,
size reduction, quality and dimension checks. Two nonblocking encoding
slots, coalescing, and a 32-entry/1MiB/60-second process-local memory limit
bound the work. If busy, corrupt, larger, unsupported or not beneficial,
return the original JPEG. No new persistent derivative storage or database
migration. The Android shared loader requests WebP only for this exact
configured first-party endpoint and respects its live eligibility check;
never add headers or caching to signed/private/third-party image URLs.

A synthetic 640x360 detailed fixture encoded to 38,624 bytes as JPEG and
12,442 bytes as WebP (67.8% smaller), with the same dimensions. Tests cover
real decode, explicit negotiation, busy fallback, TTL, and revocation /
unpublication even after a representation has been warmed. No production
flag was enabled. For all uploaded photo originals and animated GIFs,
continue preserving original media. A separate authorized image-gallery
derivative object workflow needs verified object-storage capacity, quota
accounting, source version binding, deletion lifecycle and serving ACL;
never create extra storage or relay arbitrary media blindly.

## P4c. Actual bounded OpenTelemetry tracing

Pinned official `opentelemetry-sdk==1.46.2` and added an opt-in WSGI wrapper
(`MOBSTER_OTEL_LOCAL_ENABLED=true` only; default off). One percent of
allowlisted static API routes receive a fresh local trace and at most eight
child spans. Stages are DB checkout, public topic cache read/write and
taxonomy SQL, and search dispatch. No automatic SQL/HTTP instrumentation,
inbound W3C context acceptance, propagation or remote collector.

The official SDK batches into a bounded 128-span queue with a 16-span batch.
A local exporter writes only fixed span names, allowlisted static routes
and methods, numeric status, duration, random trace/span IDs and error
booleans. It ignores all other attributes, resource values, exception
messages, events, baggage, headers and query parameters. Protected
media/dynamic-ID paths are excluded. The unsampled/disabled path keeps
the original WSGI application contract; child instrumentation is a no-op
outside a sampled request. No external tracking, API key or paid collector.

Tests exercise parent/child correlation, context isolation from supplied
trace headers, the child cap, private route exclusion, error redaction and
disabled behavior. Existing p95 aggregates remain useful for all requests;
the bounded traces explain sampled timing without exporting raw user data.
Activate only after real host CPU/log volume/retention and access checks;
remove the flag to disable. Configure log rotation/retention using the host
operator's existing policy; no new cloud logging service is required.

References: [OpenTelemetry Python instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/),
[official SDK release](https://pypi.org/project/opentelemetry-sdk/1.46.2/).

## P4. Automated encrypted backup and recovery-point monitoring

The existing PostgreSQL 18 backup-postgres.sh remains the authoritative
encrypted writer. The new host-only systemd template runs it once daily
at 20:30 UTC (02:00 IST), with a small randomized delay and no retry storm.
A separate daily check verifies that the newest completed ciphertext is
no older than 30 hours, on the approved mounted filesystem, and matches
the expected fixed-file checksum. It fails closed on missing, unmounted,
stale, symlinked or corrupt backups. It does not decrypt or delete a backup.

Source templates under deploy/selfhost/systemd/ are **not enabled** on
production. Install only on the authorized actual OCI host after:
- independently mounted zero-cost backup capacity and real restore verified;
- a dedicated operator-controlled account mobster-backup with explicit
  local Docker access and ownership of /mnt/mobster-backup mode 0700;
  Docker access is effectively host administrator access, never expose it
  to API or upload workers;
- repository at reviewed absolute path /opt/mobster/current, and a protected
  /etc/mobster/backup.env file containing only approved Compose secret paths,
  project name, public age recipient and the two verified admission flags
  MOBSTER_BACKUP_INDEPENDENT_MOUNT_VERIFIED=true and
  MOBSTER_BACKUP_RESTORE_VERIFIED=true.

The age private recovery identity remains separate/offline. The backup
health timer checks freshness and ciphertext integrity, not restorability
by itself. Systemd nonzero status and the host journal surface a failure
with no new paid notification service; configure the operator's existing
monitoring to watch these units. Enable both timers only after an actual
successful manual run and independent restore. Do not delete retained
generations until quota and recovery retention rules are approved.

The disposable PG18 CI rehearsal exercises the actual mounted destination,
fresh checksum, rejected unmounted source, unapproved adapter, stale
ciphertext and corrupt checksum before restoring the verified synthetic
archive. No live data or cloud resource is created.

## P4. Same-schema code rollout and automatic compatible rollback

The host-side release_guard.py and compose.release.yaml implement a bounded
code-only switch of two locally available immutable API image IDs. The
existing search sidecar is recreated using its **same** verified image
and existing index bind mount, so it rejoins the API's network namespace.
No builds, registry pulls, database migration, data rewind, volume deletion,
credential exposure, or unrelated service restart is performed.

The operator must first verify the live deployment configuration and
an isolated read/write compatibility rehearsal for exactly the two image
IDs, then prepare an absolute private, operator-owned JSON receipt:

    {
      "previous_image": "sha256:<actual64hex>",
      "candidate_image": "sha256:<actual64hex>",
      "migration_fingerprint": "<actual64hex>",
      "isolated_contract_verified": true,
      "backward_compatible_writes": true
    }

Both image migration and optional-schema manifests are hashed offline with
no network, and must match the receipt and each other. The fingerprint
can be obtained read-only for a trusted local image using the release tool's
LocalDockerReleaseHost._fingerprint method. Never make up a receipt or
assert backwards-compatible writes solely because migrations match.
The script verifies the running image ID, exact Compose file set and
service configuration hashes, current restricted-runtime migration readiness,
existing healthy API/search, fresh independent ciphertext checksum, and
the fixed PostgreSQL migration ledger fingerprint.

Run only on an approved actual host with all prerequisites and the matching
configured Compose environment, for example (actual image IDs required):

    python deploy/selfhost/release_guard.py --project mobster \
      --previous sha256:<current-image-id> --candidate sha256:<candidate-image-id> \
      --receipt /etc/mobster/approved-compatibility.json

Add --topic-cache only if that exact overlay is in the current deployment.
Other live/media or custom overlays deliberately fail closed. The tool checks
actual active image IDs and two consecutive readiness checks (DB, schema,
storage, passkey configuration, restricted ACL, and search health).
If a candidate fails, only one compatible previous-code restoration is
attempted, and only if the migration ledger still matches. If the ledger
changes or cannot be read, recovery requires operator intervention; it
never performs automated database rollback. A successful code rollback
returns exit status 2; unrecoverable failures return 1.

The orchestration is covered by decision/negative tests including failure
during startup, invalid receipt, unhealthy baseline, changed and unreadable
ledger, and a failed rollback without an unbounded retry loop. The disposable
Compose/PG18 workflow validates the release overlay. This is a source-ready
operator tool, not a claim of live production rollback rehearsal: actual
OCI host, independent backup and same-schema backwards-write compatibility
must first be proven with the actual deployment.

## P4. Explicit SQL timeout budget

Existing provider calls, search admission, DB checkout, rate-limit SQL,
moderation and job workers already have bounded timeouts. The remaining
original read-dominated feed/topics repository path now has an optional
transaction-local 2.5-second PostgreSQL statement timeout and 500ms lock
timeout for exact GET /feed and GET /topics requests. The cache-hit path
still avoids the query. This is not a total HTTP deadline; search gateway
paths keep their existing tighter independent budgets.

The new compose.read-budget.yaml overlay is opt-in and leaves migrations,
writes on other routes, worker transactions, file uploads and global
connection settings unchanged. Timeout cancellation follows the existing
rollback/fail-closed error path; no blind retry is introduced. Real
disposable PostgreSQL tests exercise cancellation, advisory-lock contention,
and reset after transaction rollback. Measure p95/error rate on actual
workload before enabling; remove the overlay to revert. The code-only
release guard may explicitly accept this existing overlay using
--read-budget only if its current configuration hash matches.

## P4. Private, bounded horizontal read scaling

A second stateless read-serving API lane and HAProxy overlay are now
source-ready. The primary still owns all writes, global search/discovery,
feed ranking, media, uploads, moderation, live, and background relays.
Only exact GET public taxonomy, account profile, follow-request inbox and
library read routes may be distributed. The replica's outer middleware
rejects every other method/path even if the proxy is bypassed, and accepted
requests run the identical account authentication, rate limits, RLS,
privacy and repository code against the same authoritative PostgreSQL.

The optional compose.read-scale.yaml uses the same verified local API
image, one worker/two threads and pool of three connections, with hard
768MiB RAM/0.75 CPU cap. Primary pool six plus replica three is bounded
against the existing PostgreSQL 40-connection budget; verify other
worker/admin headroom on the actual host. The replica cannot migrate or
start search discovery, notification, upload, thumbnail or maintenance
relays. HAProxy 3.2.31 balances selected reads with no retry/replay, retains
the primary for all other paths, and is bound only to localhost:8081.
The existing primary localhost:8080/search sidecar and publisher discovery
remain unchanged. No automatic paid replica or new database.

Do not enable solely because the host advertises a large RAM/CPU quota.
On the actual OCI host measure p95/CPU/RAM/connection pressure; verify
same image, shared signing keys/data, existing rate limit invariants,
and both API readiness conditions. Set the exact local image tag and
MOBSTER_READ_SCALE_ADMITTED=true only after that capacity/compatibility
rehearsal. Run read-scale-preflight.sh with the existing Compose project:
it verifies available host headroom, exact same image ID, and restricted
database readiness without starting anything. Use the optional compose
overlay only after this succeeds. Verify both active container image IDs
and ready dependencies before changing the existing ingress from 8080
to 8081. Health probes are lightweight /health, not frequent storage or
database quota checks. If necessary return ingress to 8080 and stop only
the optional services. The code-only release guard deliberately refuses
this scaled topology; return to the verified primary before code rollout.
No premature DB sharding: one authoritative PostgreSQL retains all
identity, access control, job and transactional write state.

Source tests enforce exact proxy/application route parity and replica
admission. CI additionally verifies the Compose topology and runs actual
HAProxy with two isolated synthetic HTTP fixtures, tests read distribution,
primary-only search/writes/media and healthy-primary fallback when the
replica stops. This tests routing, not real OCI capacity or production
traffic; no infrastructure is deployed by the source patch.

Reference: [official HAProxy images](https://hub.docker.com/_/haproxy).

## Native UX, pagination and existing performance features

Post-recovery audit confirmed the existing search suggestion effect uses
450ms debounce, cancellation and current query/tab/account/session
generation checks; the explicit submitted search is immediate and still
uses global discovery. Native feed uses keyed LazyColumn rows, reserved
aspect-ratio artwork, initial/append skeletons, bounded artwork lookahead
and cache policy. Native Home social reaction projection immediately shows
the pending desired state but retains authoritative receipt, replay,
session fencing and rollback behavior. Do not create a duplicate search
debounce, optimistic mutation queue, or alternate media player.

The recovered library screen had reverted to manual Load more and cold
blank rows even though the current account-scoped Room/Paging repository
was already present and compiled. The screen now reuses that repository
(page size 30, initial 50, prefetch distance 8, max displayed load 300),
keeps the original header and HistoryRow geometry, rechecks owner/session
generation, preserves warm rows while refreshing, shows cold-only 76dp
skeleton rows and context-specific empty/error states, and loads additional
pages automatically with retry. Cached metadata remains in the existing
no-backup account-scoped database; unknown/signed URLs are never stored
as playable references and are resolved only for the active account on
demand. Logout/owner transition purges remain in the existing session layer.
Actions refresh after authoritative completion, not invented success.

Restored existing Room library pagination and combined metadata database
regression tests for page order, stale generations, privacy-safe projection
and separated scopes. Actual Android device interaction still needs the
final owner-test APK; no rendered UI or frame-rate claim is made here.

Backend follow inbox already contains two independent gated improvements:
batched requester/avatar projection (avoids N+1) and signed v2 seek cursor.
Actual PostgreSQL tests compare legacy and batched projection across page
sizes, check privacy/revocation, and validate cursor ordering, expiry and
wrong-account behavior. Preserve currently validated flags and database
authoritative state; do not indiscriminately enable changes on the quota-
limited live system. Use measured actual host latency and query counts first.

The existing database-backed desired-state/idempotent receipts, scoped
password Argon2id and MFA/passkey session checks, parameterized SQL, role
and privacy policies, rate limit branches, secure host-only cookies, durable
job leases/outboxes and bounded failure/circuit instrumentation remain in
the verified candidate. Additional code-only release safeguards and the
private read-scaling lane described above do not weaken these controls.
