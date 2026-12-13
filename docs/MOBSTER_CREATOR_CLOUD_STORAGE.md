# Creator-owned cloud storage (BYOS) — corrected requirement
Status: accepted product requirement, implementation pending. 2026-12-13.
This supersedes interpreting user-owned storage as creator device disks, peer caching, pooled free accounts or community replication. The creator connects their own cloud account once, using provider-hosted consent with the fewest steps possible. Mobster account authentication remains independent (passkeys); viewers must not sign into the creator's cloud account. No paid subscription, billing activation or automatic paid fallback is authorized.

## Current code and release blockers
- `storage_provider.py` defines an upload provider contract; `optional_storage.py` selects only NeonObjectStorage. The location catalogue is not a cloud-account connection or credential store.
- Upload coordinator currently uses one adapter and provider-wide/account reservation defaults (512 MiB per creator and 1 GiB total, configurable). PR #33 adds a separate 100 MiB immediate verification limit and an Android label. It uses server-owned immutable copies and downloads for scan/metadata. Raising the UI or API cap alone is not a solution.
- PR #33 must remain gated on migration 041, real scanner availability, staging cleanup and integration verification; existing uploads are not automatically made public.
- Earlier provider selection could not be recovered from repository docs; the options below are new research, not an assertion of an earlier selection.

## Provider eligibility
Storage and public delivery are separate capabilities. Google Drive (15 GB shared) can be evaluated for private backups/import with narrow drive.file consent; its policies expressly disallow replacing a large-scale CDN. Never use it as the public recommendation streaming origin. OneDrive (5 GB shared) and Dropbox (2 GB) are private storage candidates; public streaming is disabled unless their applicable terms and operational limits are verified for this use. Dropbox Basic shared links have a 20 GB daily bandwidth limit.
Backblaze B2 (10 GB included, bounded free egress) and Cloudflare R2 (10 GB-month included, free egress, metered operations and R2 subscription) are creator-owned object-storage candidates for public delivery, not confirmed one-click or guaranteed zero-cost solutions. B2 uses scoped application keys; R2 needs a subscription and supports Cloudflare third-party OAuth for account authorization (self-managed OAuth launched June 2026). OAuth authorization alone does not issue S3 credentials, verify the selected account/bucket, or guarantee no charges. Verify exact scopes, account/bucket isolation, token lifecycle and data-plane credentials before enabling the Connect button. No automatic subscription creation or billing. Evaluate onboarding and hard spending controls, provider permission and delivery/immutability features before enabling either. Public origins should support exact-version reads and byte ranges, revocation and safe delivery. No circumvention of quotas or CDN restrictions.

Sources:
- https://developers.google.com/workspace/workspace-api-user-data-developer-policy
- https://support.google.com/drive/answer/9312312
- https://support.microsoft.com/en-us/onedrive/microsoft-storage-faqs
- https://help.dropbox.com/plans/dropbox-basic-faq
- https://help.dropbox.com/share/banned-links
- https://www.backblaze.com/cloud-storage/pricing
- https://www.backblaze.com/docs/cloud-storage-application-keys
- https://developers.cloudflare.com/r2/pricing/
- https://developers.cloudflare.com/r2/get-started/

## Versioned implementation contract (proposed, not live)
1. Storage connection registry keyed by Mobster account ID + provider + immutable provider account subject. Separate public capability and private backup capability. Encrypt scoped credentials server-side, never log them or return them to clients. OAuth authorization-code + PKCE, state, exact redirects, expiry, refresh/revocation; no provider passwords. A provider that needs scoped keys has an explicit guided setup, not fake one-click OAuth.
2. Authenticated connection/list/disconnect and capacity/preflight endpoints. Only app-created files or narrowly scoped buckets. Account-scoped quota/reservation, plus separate platform safety budget. UI shows actual free capacity and effective file limit, never advertises unlimited uploads. No pooling credentials or switching accounts to bypass limits.
3. Persist connection ID and provider upload ID on the session; use the same connection and provider on create/resume/finalize/delete. Keep existing Neon uploads readable and do not silently migrate them. Multipart/resumable transfers direct to authorized creator cloud; no whole-file buffering in Android.
4. For public uploads, preflight provider public delivery eligibility, available quota, immutable-version support, safety runtime and resource budget before transferring. Limit = minimum(provider file limit, available/reserved creator capacity, validated scanner/processing limit, configured safety limit). A provider with unknown capability/capacity fails closed. Public publish only if independently verified bytes, rights attestation and immutable delivery reference match. Use explicit published/rejected status; do not invent scan evidence or treat disconnect as safe publication. A transport interruption can be resumed or queried idempotently.
5. Index only public verified content in the existing ranking system. Serve through provider-authorized delivery without exposing credentials. When the owner revokes authorization, removes the file, exceeds delivery limits, or changes bytes, hide affected entries and stop serving until reverified. Do not substitute unverified data or make personal files public. Maintain moderation/reporting and account deletion behavior.
6. Android first-upload UX: Connect cloud storage -> provider consent or guided setup -> return to Mobster -> show quota -> choose file -> upload/verify -> published or rejected. Subsequent uploads skip consent while connected. Private storage cannot be selected for public publishing. Preserve API parity for web/iOS. Keep current app UI minimal.

## First implementation checkpoint (2026-12-13)
- `backend/mobster/creator_cloud_onboarding.py`: provider readiness catalogue, Cloudflare authorization URL with PKCE and code exchange primitives, fail-closed quota calculation. Not exposed as an HTTP route; encrypted persistent one-use state and credential storage are prerequisites.
- `MobsterConnectStorageScreen.kt`: minimal provider-picker composable matching the approved layout; readiness and connected states must come from the backend. Not mounted until the connection API is implemented. Generic cloud icons for now.
- Cloudflare OAuth registration and domain verification, B2 guided scoped-key onboarding, spending controls and actual storage adapters remain pending. No provider subscription activation, paid fallback or claim of guaranteed free streaming.
- Provider source: https://developers.cloudflare.com/fundamentals/oauth/create-an-oauth-client/ and https://developers.cloudflare.com/fundamentals/oauth/integrate-with-cloudflare/.
- Regression tests added; execution and Android compilation remain pending.

## Persistence checkpoint
- Migration 042 adds separate creator cloud connections and one-use authorization attempts. It is not applied to any database yet.
- `creator_cloud_store.py` encrypts credentials and PKCE verifiers using AES-256-GCM with account/provider/record-bound associated data. Configure a dedicated 32-byte URL-safe base64 `MOBSTER_CREATOR_CLOUD_KEY` in the backend secret store, never in source or Android. Key rotation and recovery must be established before production activation.
- State is hashed, expires in ten minutes, and is deleted atomically before code exchange. Only one current attempt per creator/provider. The database methods use dedicated psycopg connections and committed operations.
- Authorized is not storage-ready. Listing returns no credentials; local disconnect erases stored ciphertext but provider-side revocation and in-flight callback cancellation still require integration. Do not expose disconnect or callback routes until those lifecycle checks are implemented.
- Six additional unit tests added. SQL/concurrency integration tests, test execution and migration rehearsal remain pending. No billing or deployment changes.

## Consent API checkpoint
- GET `/me/storage/connections` returns provider readiness and the authenticated creator's authorization status; POST `/me/storage/cloudflare/connect` returns the provider consent URL; GET `/storage/cloudflare/callback` consumes state, exchanges the code and verifies a single authorized Cloudflare account. No tokens or account IDs are returned to Android.
- Android storage screen is reachable from My uploads and opens provider consent in a Custom Tab. On returning to Mobster it refreshes status; it displays Authorized, not storage-ready. Automatic app-link return and account selection beyond the single-account case remain pending.
- Consent defaults off. Requires `MOBSTER_CREATOR_CLOUD_CONSENT_ENABLED=true`, `MOBSTER_CF_OAUTH_CLIENT_ID`, `MOBSTER_CF_OAUTH_CLIENT_SECRET`, `MOBSTER_CF_OAUTH_REDIRECT_URI` (registered HTTPS URL ending in `/storage/cloudflare/callback`), `MOBSTER_CF_OAUTH_SCOPES` (registered scopes including account.read and offline_access), and the vault key. These values must stay server-side. Public OAuth client registration/domain verification, migration rehearsal, callback log redaction at ingress, callback concurrency/cancellation, refresh/revocation, and real consent testing are release blockers. Do not enable in production yet.
- Seven API regression tests added; not executed. No billing or bucket activation.

## R2 setup preflight checkpoint
- POST `/me/storage/cloudflare/preflight` accepts only a connectionId. The server looks up the authenticated creator's provider subject and encrypted credentials together, and probes only that connection's deterministic R2 bucket metadata. Android automatically calls this check on return when exactly one R2 authorization exists.
- No bucket creation, token provisioning or subscription activation is performed. An existing bucket is not adopted merely because its name matches. Expired credentials prompt reconnection until automatic refresh is implemented. No free capacity is fabricated: public upload stays unavailable and effective size limit stays zero until spending control and provider capability are verified.
- Current Cloudflare docs confirm R2 subscription is usage-based, temporary S3 credentials require a parent token, and OAuth can provision account tokens only with delegated scope and permission restrictions. A provider-enforced R2 zero-spend cap has not been established. References: https://developers.cloudflare.com/r2/pricing/ ; https://developers.cloudflare.com/billing/understand/usage-based-billing/ ; https://developers.cloudflare.com/r2/api/s3/temporary-credentials/ ; https://developers.cloudflare.com/changelog/post/2026-10-01-account-api-token-provisioning/ .
- Six further preflight regression tests added; execution, real-account validation and Android compilation pending.

## Credential refresh checkpoint and provider decision
- Cloudflare refresh grant is implemented and invoked automatically during R2 preflight when the access token has at most 60 seconds left. PostgreSQL row locking serializes rotations across workers and commits encrypted replacements before returning; explicit invalid_grant erases stored credentials and requests reconnection. Network/DB failure after remote rotation can require new consent. Provider-side revocation and key rotation remain pending. Six regression tests added, not executed.
- Cloudflare's OAuth client registration must explicitly enable the refresh_token grant; see https://developers.cloudflare.com/api/iam/oauth-clients/methods/create/ .
- Confirmed hard blocker: Cloudflare's current spending-limit documentation explicitly excludes R2; account-wide budget alerts notify but do not stop operations. No guaranteed zero-spend R2 provisioning under the current product requirement. Do not create a bucket or mint S3 grants until a safe provider-enforced policy is established. See https://developers.cloudflare.com/billing/manage/spend-management/ .
- Backblaze B2 supports daily storage/transaction spending caps and non-paying account transaction limits; it is a stronger candidate for strict free-only rollout, though caps, exceptions, account eligibility and onboarding must be verified. See https://www.backblaze.com/docs/cloud-storage-data-caps-and-alerts and https://www.backblaze.com/apidocs/b2-create-bucket . No provider changes or paid activation were made. Preserve R2 consent code behind its existing flag.
- R2 temporary S3 credentials require a scoped parent R2 API token and must not be minted from the OAuth token as if it were an S3 key. See https://developers.cloudflare.com/r2/api/s3/temporary-credentials/ . Actual provisioning and upload routing are still pending.

## Acceptance gates
- Account isolation, OAuth state replay, credential leakage, provider capability, unknown quotas, reservation concurrency, expiry/retry, revocation and byte mutation regression tests.
- Real free-account onboarding, upload >100 MiB within verified limits, interrupted/resumed upload, range playback, safe rejection, deletion, and Home indexing on an eligible public provider.
- No APK build/GitHub Actions, paid infrastructure changes, production DB migration or merge implied by this document.
