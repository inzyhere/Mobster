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
