# Mobster backend architecture

## Current implementation: backend v1 foundation

Firebase project: `mobster-cac5b`.

The Android app uses Firebase Authentication for Mobster identity and Cloud Firestore for a private account profile. Google sign-in for Mobster is deliberately separate from optional YouTube OAuth. A YouTube access token must never be written to Firestore or sent to Mobster backend functions.

### Account and profile

- Firebase Auth UID is the stable Mobster account identifier.
- Private profile document: `users/{uid}`.
- Current profile fields: `uid`, `displayName`, `email`, `photoUrl`, `schemaVersion`, `createdAt`, `updatedAt`.
- Profile writes use merge semantics and preserve the original creation timestamp.
- Firestore rules allow a user to read and update only their own private profile. Clients cannot assign roles or admin claims.
- Local app data remains on-device unless a feature explicitly syncs it. Signing in does not silently upload watch history or raw engagement events.

## Privacy and encryption baseline

The binding privacy, data-classification, encryption, and verification requirements are documented in [`privacy-security-baseline.md`](privacy-security-baseline.md). Treat that document as the source of truth when adding collections or sync paths. In particular, public profiles must be separate from `users/{uid}`, contact details must never be public, username reservation must be trusted and atomic, and E2EE must not be claimed before implementation and testing.

## Target data domains

These are the intended next collections; do not treat them as implemented until the corresponding client and rules land.

- `publicProfiles/{uid}`: explicitly public creator-facing profile fields.
- `users/{uid}/preferences/{documentId}`: private settings and personalization controls.
- `users/{uid}/savedVideos/{videoId}`: user-owned saved items.
- `users/{uid}/history/{eventId}`: user-owned history, subject to retention and sync controls.
- `users/{uid}/engagementEvents/{eventId}`: consented, append-only feed feedback for recommendation learning.
- `channels/{channelId}`, `follows/{edgeId}`, `posts/{postId}`, `comments/{commentId}`: Mobster-owned social graph and creator content.

## Service boundaries

1. Android client: authentication, offline-first UI, bounded sync queue.
2. Firebase Auth: identity and ID tokens.
3. Firestore: account and social data with strict per-user/public access rules.
4. Cloud Functions: privileged mutations, moderation, counters, recommendation aggregation and scheduled jobs.
5. Media engine: separate provider adapters and playback infrastructure; no Firebase dependency in the critical playback path.

## Deployment notes

- `google-services.json` is already present for the Android package.
- Enable Google as a sign-in provider in Firebase Authentication before testing sign-in.
- Deploy `firestore.rules` to the existing Firebase project before production use.
- Cloud Functions deployment may require the Firebase project to use the Blaze billing plan. Do not enable billing or deploy paid resources without an explicit owner decision.
- Never commit service-account keys, admin credentials, OAuth access tokens, or private provider cookies.
