# Mobster administration and security: implementation decisions

Baseline audited: 20f8fb5115fd8ef36c7d965e4993dfe71da78dfa.
The two owner-provided research reports agree on a private native client,
server-enforced immutable administrator identity, owner-only access, and
an existing modular backend with no extra hosted service. The longer
repository audit is the implementation register; the shorter architecture
report adds a useful cost and rollout framework. Neither is evidence that
production features are already active.

| Area | Selected implementation direction |
| --- | --- |
| Admin boundary | One Python authority, public sanitized enforcement/contracts; private Android workflow, separate signer, operator audience/device binding. No hidden endpoint or username-based authorization. |
| Authentication | Existing native account/primary proof + standards-based authenticator; opt-in consumer and mandatory operator. Authentication continuation is not a normal access token. No new identity vendor. |
| Authority and moderation | Close legacy reviewer/claim paths only with tested parity. Scoped report cases, reversible holds, reason/appeal, minimal evidence, append-only audit. Normal reporting remains available. |
| Rights | Authorized reference registrations and exact version checks first; optional evaluated perceptual candidates and human review only. No external copyrighted music retrieval or auto takedown on a similarity score. |
| Performance | Measure and optimize current DB queries, bounded client/HTTP caches and request coalescing first. No new managed cache or sharding without measured need; private grants never shared. |
| Cost | Stay within verified free quotas, default off when unknown, no paid service/account upgrade; source work is distinct from production rollout. |

## P0.1: implemented in this increment

Existing WSGI rate middleware had uncovered reviewer GET routes, passkey
revocation and credential GET, and generic exceptions could fail open for
reviewer routes. It now meters the established reviewer namespace (including
GET, POST, PATCH), reserved operator and staff namespaces, and sensitive
identity/account-security methods. Existing consumer reporting, playback and
search policies remain separate. OPTIONS is not charged by the new rules.
When the quota database is unavailable, these identity/reviewer routes
return 503, no-store and Retry-After; exhaustion returns 429 without
dispatch. Buckets still use the proven HMAC address policy; claims supplied
by clients or object IDs do not partition the enforced scope. Full
post-authenticated per-account/device controls must follow; this is NOT an
authorization gate and does not create admin API routes.

## P0.2: cryptographic foundation only

factor_crypto.py introduces RFC 4226/6238 primitives using the standard
HMAC implementation, six-digit 30-second Google Authenticator-compatible
provisioning, bounded adjacent-step acceptance, advancing-counter replay
check, versioned AES-256-GCM encryption binding account/factor/purpose, and
128-bit salted recovery codes. The existing cryptography dependency is
reused, with no new provider or hosted service. Synthetic official-vector
tests cover cipher binding/rotation, format, replay and recovery. There is
no production keyring, endpoint, DB migration, account enrollment, session
issuance, authentication policy change or new privilege in this increment.
The counter must be consumed atomically in a DB transaction before granting
a session. No plaintext seed or recovery material may enter logs.

## Remaining dependency sequence

1. Add migrations, account security state, transactional pending challenge,
   monotonic replay consumption, attempt budgets and revocation; test
   disposable PostgreSQL and every primary/refresh/recovery/legacy path.
2. Integrate Android and web completion and recovery; enrollment off until
   compatible clients, readiness, and verified key custody. Existing
   account login uninterrupted before activation.
3. Implement offline owner binding, independent operator-specific passkey
   and device proof, separately scoped operator sessions and action
   confirmations; private native app consumes only these contracts. No
   ordinary bearer token can secure an operator action.
4. Migrate reviewer routes and ordinary report dialog, case lifecycle and
   appeals, rights registry, scoped operational views.
5. Measure cache/index/provider/queue behavior and verify bounded optimizations;
   new search, media and storage behavior must preserve current contracts.
6. Rehearse, test, build reviewed private APK only after end-to-end
   security verification. No real owner bootstrap or production rollout
   until safe, verified quota and runtime readiness.

The two private research PDFs are not added to the public repository.

## P0.2a: transactional persistence candidate (separate increment)

Migration 122 introduces encrypted per-purpose factor records, a single
active and pending factor per account/purpose, bounded expiring challenge
digests with primary-proof binding, an account/purpose attempt budget and
salted, one-use recovery records. No row is inserted automatically.
FactorStore locks the active account and factor/challenge; the monotonic
counter and challenge consumption share the caller's transaction. Invalid
proofs return a typed denial instead of throwing, so future integrating
HTTP handlers must commit failure counts. A newly issued challenge cannot
reset the shared attempt budget. Enrollment revokes prior consumer sessions
and returns recovery codes only once. Recovery consumes a code and revokes
consumer sessions; the future auth service must issue only restricted reset
proof, never a normal login. There is deliberately no operator session,
owner enrollment, factor replacement/disable HTTP endpoint or consumer
session policy change yet. Do not expose these storage primitives until
all credential issuance and recovery paths enforce them.

Five disposable PostgreSQL regressions exercise migration rerun, cross-account/
purpose/binding denial, atomic concurrency/replay, attempt persistence,
session revocation, autocommit refusal and one-use recovery. Real PostgreSQL must run in CI;
the current workspace lacks a local server and the offline test runner
skips those five checks. No production migration or factor activation.

## P0.2b: consumer sign-in continuation candidate

Migration 123 binds native access/refresh sessions to the exact active factor
used at issuance. The shared Mobster consumer-session assurance predicate
is used by native bearer, refresh, credential confirmation, current session,
realtime replay and scope, native Live grants, push registration and recovery
contact checks. Legacy Firebase bearer/migration cannot replace an active
authenticator. Password and verified WebAuthn primary paths issue an opaque,
short-lived continuation only to clients that announce
X-Mobster-Authenticator: 1; a non-capable client receives a refusal and no
session. /auth/totp/verify resolves account from opaque challenge and primary
binding tokens (not submitted username/UUID); the validated code, advancing
counter, verified challenge and one-use session receipt are consumed in a
single caller transaction. Invalidated challenges are distinct from verified
ones. Failed attempts commit. No ordinary access/refresh tokens are returned
in the pending response, and recovered codes are never accepted as login
codes. The keyring comes only from separate server-secret configuration;
missing key custody fails closed for enrolled accounts.

This increment does not expose enrollment, disable/replacement or reset
endpoints, configure keys, grant operator permissions, or activate any user
factor. Android/web continuation UI and safe recovery remain release
dependencies; old compatible accounts without a factor keep their contract.
Local focused tests: 110 total, 101 passed, 9 disposable PostgreSQL tests
skipped because the local environment has no running PostgreSQL. New real
tests cover password HTTP continuation, stale native sessions/refresh,
invalidated receipts, credential-change invalidation and real WebAuthn primary proof. Require actual PG CI
before production claims. No prod migration or deploy.

## P0.2c: Android and web continuation clients

Both consumer password and passkey clients now announce authenticator
continuation support and complete the opaque pending proof before accepting
any account session. Android reuses one secure native prompt for sign-in and
all callers of primary credential confirmation, validates a bounded
continuation, accepts six ASCII digits, never saves the pending credentials,
protects the dialog from screenshots, and expires or cancels the prompt
without account state mutation. The web server stores short-lived pending
proof credentials only in the existing origin-bound HTTP-only session;
the browser receives a boolean and TTL, not proof tokens, and submits just
the code. PHP session rotation occurs at the pending and full-auth boundaries.
No access or refresh token is persisted until the verified response arrives.
No automatic retry follows uncertain network outcomes. These are sign-in
clients, not enrollment or recovery interfaces. Enrollment is still OFF.

Local Node syntax and six existing web unit checks passed. New PHP and Android
contract tests are staged, but the local environment lacks PHP/Android SDK;
existing test-only CI is extended to run PHP lint, PHP account/factor tests,
and Node tests and already runs Android JVM/lint. Do not package APK or
release either client until this source and server assurance pass actual CI.

## P0.2d: default-off consumer enrollment and restricted reset backend

Migration 124 extends the existing operator-owned activation registry with a
disabled consumer authenticator enrollment switch and separate expiring
reset-ticket storage. Initial enrollment requires BOTH an explicit reviewed
runtime readiness flag and the DB-owned switch, an authenticated native
session and recent primary confirmation. The one-time setup payload is
bound to the immutable native session; successful confirmation revokes
older sessions and returns a recovery set once. Status contains only
enabled/readiness, date and remaining count. Disable and backup replacement
require a recent full-factor reauthentication, revoke sessions/challenges,
and remove superseded secrets/codes. Enrollment cannot enable itself and
turning its gate off does not bypass an existing factor.

Recovery exchanges a verified primary continuation for a distinct
recovery-code challenge. Successful one-use backup proof issues a restricted,
ten-minute reset ticket, never access/refresh tokens. Reset enrollment
preserves the old factor until the replacement code verifies, atomically
revokes prior sessions and replaces the encrypted seed and recovery set,
then requires a new normal sign-in. Anonymous reset calls cannot select
another account by UID; challenge and reset ticket resolve the subject
server-side. Ordinary user admin rights are unchanged.

Routes are proposed source only under /me/security/totp and /auth/totp.
No runtime readiness flag/key custody configured, no real account enrollment.
Three additional disposable PostgreSQL cases cover off-gate/recent primary,
backup reset-only replacement and disable/purge. Focused local: 113 tests,
98 passes, 15 skips for unavailable disposable DB. Management/recovery UI
and actual full PHP/Android/PostgreSQL verification remain pending.

## P0.2e: consumer enrollment, management and recovery UI candidate

Android account security obtains the native factor status and shows
authenticator controls only from the server projection. The existing
identity-confirmation component is reused for enrollment, backup replacement
and disable. Secure native dialogs present a validated local RFC-compatible
manual setup key and six-digit confirmation; backup codes are displayed
once in a protected in-memory view. Manual Google Authenticator setup works
on the same phone and adds no QR dependency or external QR service.
No secrets are automatically copied, saved or transmitted to another provider.

Both Android and web login continuations now offer one-use backup-code
recovery and a restricted reset ceremony; no normal session until a fresh
primary + new authenticator sign-in. Web reset ticket and enrollment
identifier remain server-side, with strict origin/expiry/attempt controls;
only the one-time setup key and resulting recovery codes are shown in the
ephemeral UI. Initial enrollment is still gated by the backend readiness
and activation flags; no account enrolled in production. No new dependency.
Local Node syntax and six existing web tests pass; Android/PHP/backend
integration verification remains required. Consumers without an authenticator
retain the existing login flow.

### Bounded rate-limit writes

A fixed-window reservation now atomically increments only while below the configured limit. After the window saturates, the conditional PostgreSQL upsert returns no row and the request is denied without rewriting the counter or refreshing retention. Existing oversized historical counters remain denied until the window changes. The ordered per-client/global prefix, protected-route fail-closed behavior, retry-after calculations and transaction rollback are preserved. Expired bucket cleanup uses monotonic per-worker throttling (at most one attempt per 120 seconds), a non-blocking transaction advisory lock, 256-row SKIP LOCKED limit, 100 ms cleanup query timeout and a savepoint so maintenance cannot erase a successful reservation. No new infrastructure or caching of mutable security decisions. Real isolated PostgreSQL concurrent-admission test ensures 24 parallel attempts against a limit of five admit exactly five and store exactly five, with a fresh window admitting again. Local mock tests are not a substitute for that CI result. Measure the resulting database reservation/queue workload before any broader cache or sharding proposal.
