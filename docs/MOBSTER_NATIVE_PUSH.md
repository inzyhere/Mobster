# Native background push delivery

Status: native producer, delivery outbox, HTTP v1 transport, registration, authenticated rich receiver and demand-driven WSGI relay implemented in source; **not enabled or connected to production**. See [social notification flow](MOBSTER_SOCIAL_NOTIFICATION_FLOW.md). Native passkeys remain the only account authentication authority. Existing legacy FirebaseAuth registration cannot be reused as native registration.

## Architecture and acceptance gates

- PostgreSQL notification inbox remains authoritative. Existing realtime journal delivers foreground invalidations. Do not push ephemeral room presence, every reaction counter change, or public feed invalidations.
- FCM is a transport only, using the existing Android messaging dependency and server-side Google OAuth credentials. No Firebase Auth, Firebase Functions deployment, paid worker activation, background Android service or credentials in the APK.
- Use the existing tested v1 client contract until AndroidConfigV2 SDK and installation-ID registration are verified. The v1 transport sends short-lived data-only envelopes containing an opaque notification ID and a unique native installation binding ID. Never include account names, comments, private content or access tokens. No public topics.
- Existing migrations: account/session-owned device bindings with globally unique provider registration, per-installation rotating binding ID, timestamps and revocation. Native authenticated register/revoke routes must derive ownership from the session, never a submitted account ID; stale registration requests must not silently transfer another account's device. No historical backfill on opt-in. Store registration secrets access-restricted and never log them.
- Transactional delivery outbox from new inbox rows; unique notification/binding pair; bounded batches, leases and retry budget with jitter. Recheck current active account, session/binding, pushEnabled, unread and shared inbox visibility immediately before dispatch. Preference changes and logout stop future sends. No notification network calls inside producer transactions.
- Native Android: request POST_NOTIFICATIONS contextually, sync registration only with native opt-in/session, rotate on account change and token refresh, clear local binding before logout even offline, cancel local notifications on account change. Validate schema and current local binding before fetching current authenticated activity and avatar; public lock-screen version stays generic. Deduplicate by notification ID; reconcile inbox on tap, reconnect and onDeletedMessages. Do not trust a push as proof that the recipient can still view a notification. Disable legacy FirebaseAuth-only registration for the native path. Test foreground suppression to avoid duplicate alerts.
- A successful FCM response means accepted by FCM, not delivered. Explicit UNREGISTERED revokes only the exact registration version; ordinary 404, 401 and 403 are configuration failures. Retry transient failures with bounded exponential backoff and respect Retry-After. Malformed payloads must not delete a device registration.
- No claim of continuous delivery if backend sleeps, device lacks Google Play services, app is force-stopped, notification permission is denied, or OS/OEM restricts delivery. Inbox catch-up remains necessary. Validate an existing free, durable dispatch runtime before activation; do not purchase a worker or billing plan.

## Verification before rollout

Run transport unit tests, fresh and upgrade migration rehearsal, cross-account authorization and race tests, worker restart/retry tests, Android compilation and device tests (foreground, background, process killed, force stop, offline, logout/account switch, token rotation, opt-out and disabled categories). Verify actual FCM credentials and production delivery separately. Production activation remains gated on actual credentials, migration and device verification.

Official references:
- https://firebase.google.com/docs/cloud-messaging/send/v1-api
- https://firebase.google.com/docs/cloud-messaging/error-codes
- https://firebase.google.com/docs/cloud-messaging/android/receive-messages
- https://firebase.google.com/docs/cloud-messaging/send/v2-api

For managed hosting, set the approved dedicated FCM JSON as the private runtime secret `MOBSTER_FCM_SERVICE_ACCOUNT_JSON` (or use the existing Google ADC secret-file path). The server validates project and OAuth token endpoint, restricts scopes to firebase.messaging, and reports only redacted configuration errors. Never commit or include the JSON in a build artifact. Keep delivery and registration flags disabled until an actual validation-only FCM request succeeds.
