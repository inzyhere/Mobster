# Mobster native accounts

The Android account entry point uses Credential Manager. The shared Python API verifies WebAuthn responses, issues opaque Mobster sessions and stores optional Argon2id credentials in PostgreSQL. The account UUID survives a username claim, credential replacement and migration from a verified legacy UID.

## Hosting and Android association

Choose a long-lived HTTPS relying-party hostname controlled by the project. A project-owned hosting subdomain works. Passkeys created under a staging domain stay scoped to that relying party. Keep the test signing certificate on the staging domain and the release signing certificate on the production domain.

Configure `MOBSTER_WEBAUTHN_RP_ID` and `MOBSTER_WEBAUTHN_RP_NAME` on the backend. For Android, configure `MOBSTER_ANDROID_CERT_SHA256` with the verified signing certificate fingerprint; the backend derives the matching APK-key-hash origin and serves the same fingerprint in Digital Asset Links. Set `MOBSTER_WEBAUTHN_ORIGINS` when explicit web or separately managed Android origins are required. Origins are an explicit JSON array of HTTPS web origins and Android origins. The Android origin is `android:apk-key-hash:` followed by the unpadded base64url SHA-256 digest of the DER signing certificate. Set the Android build property `MOBSTER_ACCOUNT_API_URL` to the shared API's HTTPS origin. The API and relying party can have different hostnames.

Publish `/.well-known/assetlinks.json` at the relying-party hostname, with a direct HTTP 200 response and an application/json content type. Use the relation `delegate_permission/common.get_login_creds`, Android package `com.inzyhere.universalvideoextractor` and the colon-separated SHA-256 certificate fingerprint. The Python host can serve this file when `MOBSTER_ANDROID_CERT_SHA256` is configured. A separate static host can serve the same JSON. Firebase Hosting provides HTTPS subdomains for this association independently of Firebase Authentication.

## API contract

All routes use the `/v1` prefix. Send JSON over HTTPS. Account management routes require a Mobster bearer access token.

| Flow | Requests |
| --- | --- |
| New account | POST `/auth/accounts` with `{"credentialMethod":"passkey"}`. Send the returned publicKey to the authenticator. POST challengeId and credential to `/auth/passkeys/signup/verify` to receive a session. |
| Returning account | POST `/auth/passkeys/authentication/options` with an empty object for discoverable credentials. POST challengeId and credential to `/auth/passkeys/authentication/verify`. |
| Optional password | POST username and password to `/auth/username-sessions`. |
| Username | POST username to `/auth/usernames/availability` for availability and suggestions. POST the chosen username to `/me/username` while signed in. |
| Account security | GET `/me/credentials`. Sign in again with the same account and POST its new access token as proofToken to `/auth/confirm` using the original session. The proof session is consumed. Confirmation expires after five minutes. |
| Add a passkey | POST `/auth/passkeys/registration/options` and `/auth/passkeys/registration/verify` with the confirmed session. |
| Change a credential | DELETE `/me/passkeys/{credentialId}` or POST `/auth/password` with a password string or null. Credential changes revoke the account's sessions. |
| Sessions | POST refreshToken to `/auth/refresh`. POST an empty object to `/auth/logout` with the current bearer token. |
| Legacy migration | Send a freshly authenticated legacy ID token as bearer to both `/auth/passkeys/migration/options` and `/auth/passkeys/migration/verify`. Verification enrolls the passkey on the UUID mapped to the verified UID. Existing mobile clients with stale credentials require fresh proof of ownership. |

## Validation and rollout

Apply the ordered migrations on an isolated database and run `PYTHONPATH=backend python -m unittest discover -s backend/tests`. Set `MOBSTER_AUTH_TEST_DATABASE_URL` to a disposable PostgreSQL database to include signed registration, assertion, password changes and UUID preservation. The integration tests create and clean up a dedicated schema.

The legacy Android library, notifications and social features still have Firebase UID and Firestore dependencies. Verify data access under Mobster sessions and the migration of existing users' cloud data before a production cutover. Keep the legacy service available to existing clients during validation.

[Android Credential Manager](https://developer.android.com/identity/credential-manager/prerequisites) · [Firebase Hosting domains](https://firebase.google.com/docs/hosting/default-site)

Native sessions do not fall back to legacy Firebase routes. Features still using those routes must be migrated individually; they are unavailable to native sessions rather than operating under a different identity. A configured `MOBSTER_ACCOUNT_API_URL` also supplies the shared platform origin for legacy-compatible platform requests.

Android refresh-token rotation persists the replacement session before honoring UI cancellation. If a rotated response cannot be validated or saved, the client clears the consumed local session and requires sign-in again. Username claims remain bound to the original signed-in account.

The native Me tab loads the shared API profile, displays server-provided counts, refreshes after returning from account management, and does not compose the legacy Firebase profile/library/social views for a native owner. Account management uses GET and PATCH `/me/profile` for display name and bio, independently of credential-list loading. Native profile avatar uploads, library sync, notifications and community still require migration; the existing legacy UI is retained for legacy users.

### Native library API

Migration 022 adds account-scoped saved, liked, disliked and watch history entries. `GET /v1/me/library/{kind}` accepts `limit` (1–100) and an optional `cursor`; `POST` accepts explicit `put`, `remove` or (history only) `clear` actions. All requests require an authenticated account. The service stores metadata, never fetches submitted URLs, prevents simultaneous like/dislike, and keeps the newest 500 history entries. Other collections have a 5,000-entry limit, returning a conflict instead of silently removing existing entries. Android client integration and authorized legacy Firebase data transfer are separate rollout steps; no production migration is applied by this commit.

The native Android library now exposes paginated saved, liked, disliked and history collections with server-confirmed removal, history clearing, and playback navigation. Playback history writes use a bounded in-memory queue scoped to the captured account; failed synchronization is surfaced, and no Firebase write is attempted for native sessions. Player save/like/dislike controls, offline retry persistence, and verified legacy import remain separate work.

The native player and active Shorts page now load private reaction state through `POST /v1/me/library/state` with a JSON URL (rather than putting video URLs in request query logs). Like, dislike and save changes use the shared bounded queue with a captured owner; toggles read the current server state before sending an explicit put/remove. Double-tap like is an explicit selection, not a toggle. UI selection is refreshed from the API after writes; provider ratings and legacy Firebase interactions remain separate. No migration beyond 022 is required for this endpoint. Cross-device concurrent toggles are last-write-wins; offline durable retry and native recommendation feedback are not yet implemented.

Native recommendation inputs now use a bounded active-account in-memory event buffer, cleared when the account changes. Watch/search events, reversible satisfaction and server-confirmed library actions feed the existing ranker without Firebase writes or legacy cloud-learning worker scheduling. Native ranker preferences have a separate UUID namespace; legacy creator and YouTube preference data are excluded. History and search clearing remove corresponding in-memory signals. This is session-only personalization: historic library selections, cross-device engagement sync, durable feedback, consent UX and complete worker migration are not yet implemented.

Native recommendation persistence is now an explicit opt-in in the Me tab. It saves at most 512 KiB/1,000 recent events in an Android Keystore AES-GCM encrypted AtomicFile under noBackupFilesDir. Authenticated encryption binds the cache to the account UUID and API origin. Writes are coalesced on an IO coroutine; the newest few seconds can be lost if Android kills the process. The user can disable persistence or clear local recommendation signals independently of server-side library/history. Sign-out and account switches erase the cache and its key; corrupted or mismatched caches are rejected. No automatic engagement uploads, polling or cross-device recommendation synchronization are enabled. Device tests and production migration remain pending.

### Optional private cross-device recommendation sync (backend)

Migration 023 adds a single account-scoped snapshot with consent and a monotonic revision. `GET /v1/me/engagement` returns `enabled`, `revision` and `events`; `POST` accepts `enable` with `expectedRevision`, `replace` with `expectedRevision` and `events`, or explicit `disable`/`clear` actions. Sync is off for new accounts. Enable does not upload anything; only a subsequent authenticated replace may store data. Stale revisions return 409; clients must reload and must not blindly retry a pre-clear snapshot. Disable removes snapshot data and increments the revision; clear does the same while preserving the consent flag. The disabled row is a revision tombstone. Each snapshot contains at most 200 events/32 KiB compact JSON, omits thumbnails and is private to the account, not a shared model-training dataset. Android consent and conflict resolution UI are not yet connected. Clients must communicate that uploaded search and viewing metadata is stored on the shared backend; no automatic uploads are authorized by local-cache consent. Clearing watch/search history across both library and cloud snapshots requires coordinated client integration before rollout. No production migration is applied by this commit.

Android manual recommendation transfer is connected through the native Me screen. Status, enable, load, upload, clear and disable require explicit user actions; uploads replace the bounded server snapshot and never automatically retry a revision conflict. Loading replaces local signals after confirmation, and is required before uploading except on first-ever consent. Local privacy deletions invalidate the upload baseline. Search deletion requests also prune matching cloud search signals; network failures are surfaced. Confirmed library history deletion prunes matching cloud watch events in the same transaction when migration 023 exists. These are explicit transfers rather than automatic multi-device merge; other devices must reload. No production activation or device verification is performed by this commit.

Native community text posts reuse existing PostgreSQL social_post/content_item tables and the moderated publishing API. Signed-in users can browse approved public text posts, submit public text with an idempotency key, and see their own submissions and real moderation status. Read routes GET /v1/community/posts and /v1/me/posts use keyset pagination; public reads exclude both directions of account blocks. The Android Me tab exposes Community & posts. Media posting, follow/comment interactions, notifications and legacy data migration remain pending. No new schema migration or production changes are required for this slice.

### Native notifications inbox

Migration 024 adds a private activity inbox with account-scoped pagination, mark read/unread and dismiss. The Android Me tab uses `/v1/me/notifications` on demand; it does not use Firebase or background polling. A trusted new-follower event producer is available, with deduplication per recipient/actor. It must be invoked transactionally by the forthcoming native follow service; no synthetic events are created. Dismissed rows retain deduplication state; retention and other event types remain to be designed. Push delivery, legacy notification import and production migration remain pending.

Native community follow/unfollow uses the existing account_follow graph and POST /v1/me/follow with an explicit desired state. A newly inserted relationship produces a deduplicated recipient notification in the same database transaction; repeat follows do not create new notifications. Self-follow and blocked/inactive targets are rejected, and community listings include the viewer's follow state. The Android community updates matching author rows only after server confirmation. This is public-account following only; private accounts, follow requests, block management, follower lists and external creator follows are not implemented here. Native follow requires migration 024 for transactional notifications. No new migration or live database mutation was performed.
