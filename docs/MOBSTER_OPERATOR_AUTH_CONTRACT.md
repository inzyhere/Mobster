# Operator authentication v1 draft contract

Source implementation only. `MOBSTER_OPERATOR_AUTH_READY` defaults off. No operator account, signing fingerprint, secret, private APK, deployment or production migration is implied by this contract. Admin client lives in the owner's private repository. Keep consumer authentication and operator sessions separate.

## Required server readiness

* Separately configured `MOBSTER_OPERATOR_RP_ID=admin.mobster.online`, `MOBSTER_OPERATOR_ANDROID_ORIGIN=android:apk-key-hash:<verified-admin-certificate-base64url>`, separate `MOBSTER_OPERATOR_FACTOR_KEYRING_JSON` and `MOBSTER_OPERATOR_FACTOR_ACTIVE_KEY_ID`. Key material must not overlap consumer keys. No literal secrets in code, docs, logs, APK, or CI output.
* Offline owner verified immutable subject, generation, operator-only credential public key and initial counter, device P-256 SPKI, encrypted operator TOTP. Owner authority is empty by default. Runtime must have SELECT only on `mobster_operator_authority`, INSERT only on `mobster_operator_audit`, no privileged role memberships; explicit least-privilege grants to runtime state tables. Provisioning/recovery and exact APK signing certificate association are not implemented by this draft.
* Gunicorn preserves trusted `RAW_URI`, matching `/v1` + resolved route. The ASGI adapter is not yet verified for operator raw targets. No consumer Bearer, cookie, Firebase or username fallback. Default-off and unsupported routes return 404.

## HTTP wire contract

All JSON is UTF-8, bounded 64 KiB, exact route without query for auth; failed or disabled auth returns generic 400/401/404/503. All responses no-store. Operator tokens are opaque random 32 bytes encoded unpadded base64url, never logged or put in URLs. Request header `Authorization: Operator <token>`, not `Bearer`. Refresh token only used on refresh challenge and rotation.

| Route (relative to `/v1`) | JSON / proof | Response |
|---|---|---|
| POST `/admin/auth/options` | `deviceId` (offline-provisioned UUID) | `challenge`, `accountId`, `deviceId`, `generation`, `contextSha256`, `publicKey`, `expiresInSeconds` |
| POST `/admin/auth/verify` | `challenge`, `credential` (WebAuthn response), `signature` (P-256 DER base64url), `code` (six digits) | operator audience, session ID, access/refresh pair and expiry |
| POST `/admin/auth/challenge` | Operator token; `kind` (`request`, `refresh`, `step_up`), `contextSha256` (base64url 32-byte hash, null for refresh) | server nonce with account/device/generation/session/context. Step-up also returns fresh `publicKey` options |
| POST `/admin/auth/refresh` | refresh token, signed challenge headers, `{}` | new access/refresh pair; device-proven reuse revokes family |
| POST `/admin/auth/step-up` | access token, signed challenge headers; `actionSha256`, `credential`, `code` | `receipt`, `expiresInSeconds` |
| GET `/admin/auth/session` | access token, signed challenge headers, no body | `audience`, `sessionId` |
| POST `/admin/auth/logout` | access token, signed challenge headers, `{}` | `loggedOut` |

Signed challenge headers: `X-Mobster-Operator-Challenge: <opaque>`, `X-Mobster-Operator-Signature: <DER base64url>`. `operator_proof.py` is the definitive encoding. Domain `Mobster operator proof v1` + NUL, followed by uint32 big-endian length-prefixed fields: account UUID 16 network-order bytes, generation uint64 big-endian, device UUID, ASCII kind, SHA256 of ASCII challenge token, context hash, session UUID or empty for login. P-256 `SHA256withECDSA` using the enrolled device's private key. Request context is SHA256 of `Mobster operator request v1` + NUL + length-framed ASCII uppercase method, full raw ASCII `/v1/...` request target, SHA256(exact transmitted body bytes). Server returns refresh and login context; sign exactly the returned context after validating its purpose/account/device/session. Step-up binds exact sensitive action request body including target revision. Each challenge and receipt is single-use. Future scoped mutations must consume action receipt in the same transactional write/audit; no generic CRUD by arbitrary SQL.

Five-minute access, 15-minute idle, eight-hour absolute. A fresh login revokes previous operator families. No recover-from-email-only, no provision from anonymous endpoint. Offline owner rotation and exact transport integration still require independent verification before activation. The device key belongs in Android Keystore and session tokens are memory-only. Do not persist seed, token, passkey assertion or challenge in app storage. No live admin account is configured in this source change.

## Scoped operational reads (source-only)

All of these use the signed operator request headers and exact raw v1 target,
empty GET body, explicit Operator token and append-only audit. An ordinary
consumer bearer or disabled authority cannot invoke them.

* GET /admin/overview: observedAt, five bounded database queue/lease probes.
  Each has value, atLeast (lower bound at 1000), and observed/unknown status.
  Provider transfer quota and external service availability are unknown, not
  inferred from a database check. No live provider or quota consumption.
* GET /admin/health: timestamp, database reachable and authenticated operator
  session, worker/storage/provider availability unknown if not verified.
* GET /admin/cases?state=pending&limit=25&cursor=...: public content/comment
  reports only, allowlisted pending/dismissed/removed states, 1–50 page limit,
  bounded canonical cursor. No reporter/author identity, body, title, URLs,
  private messages, arbitrary filters or raw evidence. Independent reviewer
  conflict exclusions and existing RLS stay in force.
* GET /admin/cases/{caseId}: same scope, exact reported subject IDs and
  lifecycle states; no evidence preview yet. Missing/ineligible case 404.
  The case ID is included in the immutable authorized-read audit. Revision 0
  means a report has not yet been triaged; new case state is additive.

Case decisions, evidence grants, live/ephemeral-specific cases and scoped
privacy requests require separate implementation. Do not infer that a report
is proof of a violation or automatically remove content from these reads.

## Text case decisions (source-only)

All actions use exact raw target and body in the signed request. Triage is a
revisioned metadata update. Sensitive evidence and decisions require a
separate one-use exact-action step-up receipt in an
`X-Mobster-Operator-Step-Up` header; the receipt is not included in the JSON
body. A stale revision, stale evidence, policy conflict or changed target
returns 409; the spent proof/receipt and denied audit remain recorded.

* POST /admin/cases/{id}/triage: expectedRevision, priority
  (normal/high/urgent), triageState (open/in_review).
* POST /admin/cases/{id}/evidence: expectedRevision, purpose
  (review_reported_text). Returns only the precise currently eligible,
  reported public text; no private messages or media. Fresh proof stores
  a five-minute evidence digest bound to session/revision, not the text.
* POST /admin/cases/{id}/decisions: expectedRevision, action
  (hold/release/dismiss), policyCode from report reason taxonomy.
  Hold/dismiss require current reviewed text. Hold changes existing
  moderation gate to limited or comment state to pending, never erases
  the material. A narrow database trigger prevents approving an active hold.
  Release restores only the exact unchanged eligible subject and cannot
  override rights/safety/withdrawal/other restrictions. Otherwise it returns
  released_not_restored. No permanent deletion. The immutable decision and
  recipient's durable notice/outbox intent are atomic with the decision.
  Notification delivery and consumer appeal UI are not wired yet.

Coverage is reported public text posts and text-only comments. Media evidence,
nonpublic case evidence, live-specific cases, private-account appeals, and
complete consumer surface/device verification are not covered by this source
milestone. The feature remains off until scoped end-to-end tests pass.

## Rights reference registry (source-only)

Signed reads: GET /admin/references?state=pending&limit=25&cursor=<uuid>,
GET /admin/references/{referenceId}, GET /admin/references/{referenceId}/matches?limit=25.
Reference creation and approve/retire require fresh exact step-up, not an
ordinary consumer credential.

POST /admin/references accepts contentId, declarationId, territory (WORLD or
two-uppercase-character label), validFrom, validUntil (UTC dates, bounded
renewable window), and proofSha256 (separate authorized evidence document digest
verified out of band). The media digest is **server-derived**, not trusted input:
an existing public verified Mobster upload, current independently accepted
rights declaration, matching immutable object version and clean scan. The
registry rejects self-review, self-attestation and expired or duplicate
references. The operator must verify actual ownership/scope of the evidence
before approval; a document hash alone does not establish copyright.

POST /admin/references/{referenceId}/actions accepts expectedRevision and
approve or retire; it rechecks current declaration and verified source before
approval, commits an immutable rights event and never changes content state.
Matches are bounded exact SHA-256 candidates among other owners' verified,
currently public clean uploads, not determinations of infringement. No media
file is downloaded or scanned from an external service. No automatic removal,
claims, licensing determination, similarity fingerprints, continuous crawler,
appeal adjudication or actual rights-provider access in this source milestone.

### Recipient appeal adjudication (migration 134)

The signed operator routes are `GET /v1/admin/appeals?state=submitted&limit=25[&cursor=<uuid>]`, `GET /v1/admin/appeals/{appealId}`, `POST /v1/admin/appeals/{appealId}/evidence`, and `POST /v1/admin/appeals/{appealId}/decisions`. The page uses a canonical query order, bounded limit 1–50 and opaque IDs; it does not expose statement text. The evidence endpoint requires a fresh exact-body step-up for `{"expectedRevision":1,"purpose":"review_appeal_statement"}`; the separate decision endpoint requires another exact step-up, current appeal revision, current case revision (nullable when unavailable), action and enumerated reason. Review evidence is volatile and the statement digest/revisions are bound to the decision. The single owner Inzy may also have made the original moderation decision; this is review by an authority independent of the appellant, not independent second-human review.

SQL security-definer functions expose only bounded appeal metadata and the specifically reviewed statement. Rollout must grant only the named function signatures from migration 134 to the restricted operator runtime role, never migration-owner membership or general bypass-RLS. Request admission and sensitive receipts are consumed within the same transaction and bind the exact raw target/body. The transaction must roll back all mutations if the decision conflicts. An overturn only releases the matching existing platform hold using the conservative case service; it cannot restore withdrawn, independently restricted, unavailable or privately scoped content. Recipient inbox reports the actual resolution and effect, not automatic restoration. Consumer notice/appeal routes are still separately gated; no production activation is implied.

### Consumer account status Android surface

Account status is reachable from Notifications and More account options. It fetches only the recipient's verified native session, with owner/generation fencing and no shared disk cache, never accepts recipient or content IDs from the caller, and uses the opaque notice ID. The response includes `appealEligible` from the server's current 30-day window; the client never infers permission from a device clock. Missing eligibility fails closed. Appeal and withdrawal are explicit actions, at most one appeal per notice, revision-guarded withdrawal, no optimistic decision or automatic mutation retry. A failed/ambiguous update clears stale actions until a new server page. The source is available before activation: disabled server returns an unavailable state, not an empty successful inbox. An accepted appeal may release the platform hold without restoring unavailable or separately restricted content. No administrative or other user's data is exposed; external OS notification delivery is not implemented by this screen.

### Operations diagnostics (migration 135)

The signed GET /v1/admin/operations endpoint returns aggregate-only, bounded queue observations, local monthly reservation counters and PostgreSQL shared-buffer statistics for the current database. Each static query has a savepoint, a 250 ms statement timeout, up to 1,001 sampled rows and no provider requests; missing migrations, privileges and timeouts are explicitly unknown. Oldest age is for a bounded sample and the recent rate-limit bucket count is neither user count nor total requests. Reserved application bytes/operations and configured local ceilings are not actual provider billing or transfer quotas. Cloud quota remains unknown. Database buffer hit ratio is cumulative since the database statistics reset, not an HTTP/Android cache hit rate. No raw queries, IDs, secrets, addresses or records are returned. No automatic polling. Rollout requires scoped SELECT grants on the allowlisted queue and budget tables; no additional mutation grants, database owner role, provider traffic or paid instrumentation. The migration adds only the private pending moderation-notice index and an aggregate audit event. Use these measurements to identify a real bottleneck before applying wider caching or sharding; no speculative repartitioning is part of this change.

### First-party media review grant foundation (migration 136; not an exposed route)

A grant records only an immutable snapshot digest, reported case and revision, content and signed operator session IDs, short expiry, and bounded reserved bytes. No media, provider key, URL, or bearer token is persisted. Initial eligibility is deliberately narrow: directly reported Mobster catalogue uploads from the active public creator with no private-mode transition, exact immutable Neon object identity and size, clean current safety assessment, and independently accepted current rights declaration. External URLs, private or transitioning accounts, draft/withdrawn/quarantined/restricted media, avatars, galleries and comments-with-media are not in this first lane. The reported case is locked and snapshot revalidated at issue, each exact canonical range reservation and pre-response authorization; maximum two MiB per range and 64 MiB per short grant, with three separately disabled-by-default provider/egress/operation reservation scopes. A future HTTP adapter must consume exact step-up for issuance, bind each range to signed request proof, commit quota before I/O, fetch only the exact immutable object range outside the database transaction, verify provider version/length/range, then revalidate active authority/session/case/asset before returning bytes, and audit admission versus completion separately. No public or direct storage URL, no background retrieval, no auto-removal, no permanent download. Reservation alone is not evidence viewed; later an explicit reviewed-evidence action must precede any hold. This change does not enable the route, player, storage reads, or media moderation decisions. No new paid resources.

### Bounded media byte gateway (migration 137)

The private operator gateway adds POST /v1/admin/cases/{caseId}/media-grant with body expectedRevision and purpose review_reported_media, requiring one-use exact signed step-up. GET /v1/admin/cases/{caseId}/media?grant={grantId}&first={decimal}&last={decimal} is a canonical signed read, not a URL for a provider or a consumer playback endpoint. Reject HTTP Range/conditional overrides and noncanonical queries. One authenticated signed range reserves the bounded span in the existing budget transaction; after that transaction commits, a dedicated configured HTTPS Neon adapter with no ordinary automatic retries reads the exact object version and If-Match range. Check 206 status, exact length/range, ETag, LastModified, bounded bytes and end-of-stream, close provider body; then recheck authority, device, active session, grant, case revision, current rights/safety and audience in a fresh transaction before preparing a no-store binary response. Two response slots remain occupied until response consumption/close. No provider URL, external media, cached content or permanent download is returned. Audit grant issuance, range reservation and response readiness as separate append-only events, with trusted grant and server-generated range correlation IDs, never claim the device received/watched content. Failed/abandoned reads spend the reservation; privacy race or revoked access returns no bytes. The three operator_review application ceiling counters are visible in aggregate operations, distinct from provider bills. All routes require operator auth, explicit separate media readiness and three nonzero local limits; dedicated storage adapter is initialized only then. Actual production remains disabled. A prepared range is not a reviewed-evidence decision; separate evidence confirmation, reversible media holds, native bounded player and full PostgreSQL/Android verification remain necessary.

### Explicit media evidence and reversible decisions (migration 138)

A prepared range now updates grant-local prepared bytes and latest server-generated range correlation ID in the same revalidation/audit transaction. The binary response includes X-Mobster-Review-Range-Id. This does not prove receipt, full playback or human review. POST /v1/admin/cases/{caseId}/media-confirm requires separate exact action step-up, expectedRevision, grantId, rangeId, and purpose confirm_reviewed_media. It validates current report, current independently cleared immutable media snapshot, current unexpired grant, latest prepared range and positive prepared bytes, then records a short-lived explicit acknowledgement. A prior range reservation alone, stale revision, different snapshot, expired grant, retry of the same confirmation or other session cannot authorize a decision. Media holds/dismissal use only a fresh confirmed matching snapshot; text evidence continues its prior path. The existing reversible hold table tags the evidence digest as text or media; release of a matching media hold can restore only when the current media snapshot and applied content update timestamp still match and every current independent visibility/rights/safety/availability check passes. Changed/disallowed content is not restored, and no automatic infringement decision or permanent deletion is introduced. The append-only audit distinguishes reservation, prepared response, explicit review confirmation and actual moderation decision. No production or APK activation.

### Scoped account security support (migration 139)

Default-off GET /v1/admin/accounts?username={exact-lowercase-username} and GET /v1/admin/accounts/{accountId} expose only coarse account security metadata: public identifier/username, account status, privacy mode, creation date, consumer authenticator presence, bounded passkey and unrevoked-session counts, and control revision. No search enumeration, emails, phone numbers, credentials, token hashes, device labels, private posts or impersonation. No self-target or deleted accounts. SQL security-definer functions reuse the transaction-bound exact signed request admission from migration 134 and require explicit EXECUTE only, rather than broad credential-table access. POST /v1/admin/accounts/{accountId}/session-revocation requires exact one-use step-up, action revoke_consumer_sessions, expectedRevision, and enumerated security reason (reported_compromise, account_owner_request, credential_risk). This is all current native consumer sessions and outstanding consumer factor continuations/reset tickets at the action time, with account lock, 256-row bounds and revision/append-only action audit; not a password reset or removal of passkeys/TOTP, not a change to account status/privacy/profile/content, and not a permanent ban. Users can sign in again using their existing credentials. Parent-session revocation invalidates refresh and access; no raw session IDs are returned. The operator is responsible for a documented legitimate security reason. Read and action audit target metadata is populated only from trusted service result. Requires independent readiness and actual restricted PostgreSQL validation; no production action or APK. Account suspension or deletion is not implemented here: enforce and audit every relevant access/issuance path and restoration policy before claiming a lifecycle control works.
