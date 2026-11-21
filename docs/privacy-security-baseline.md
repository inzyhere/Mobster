# Mobster privacy and security baseline

Status: engineering requirements; implementation must be verified feature by feature.

## Product rule

Mobster must protect user privacy by default and minimize the data it collects. Convenience must not depend on exposing personal contact information.

A Mobster username is the shareable identity. Email addresses, phone numbers, authentication credentials, provider tokens, and private account identifiers are never public profile fields.

## Data classification

### Private account data
Stored under `users/{uid}` and readable only by the authenticated owner:
- Firebase UID and account metadata
- Email address and private account photo URL
- Private preferences and privacy controls
- Private watch history, saved items, and engagement data when the user has enabled the relevant sync

Never copy private account fields into public profile documents or public API responses.

### Public profile data
Stored separately under `publicProfiles/{uid}`. Only explicitly approved fields may be published:
- Username and normalized username lookup key (only if required by the lookup design)
- Display name and avatar selected for the public profile
- Optional biography and creator links, only when the user chooses to publish them
- Explicit profile visibility and discoverability settings

Never include email, phone number, Firebase authentication tokens, provider tokens, private watch history, or private engagement signals.

Public profile visibility must be enforced by Firestore rules and trusted backend operations, not merely hidden in the Android UI. Private profiles must not be discoverable through public queries. Username uniqueness/reservation must use a trusted atomic operation; clients must not be allowed to claim or overwrite another user's username.

## Contact and discovery rules

- No contact-book upload or phone/email-based friend discovery by default.
- Users may share their username themselves.
- Username search must respect discoverability and blocking settings.
- A username is not consent to reveal contact details or permit unsolicited contact.
- Do not expose personal contact information in profiles, search results, comments, feeds, notifications, analytics, logs, or error messages.
- Any future messaging feature must include user controls such as message permissions, blocking, and reporting.

## Encryption requirements

### In transit
- Use HTTPS/TLS for all network communication.
- Never disable certificate validation in production.
- Do not put secrets or access tokens in URLs.

### At rest
- Firebase-managed encryption at rest is a baseline, not end-to-end encryption.
- Use Android Keystore-backed cryptographic keys for sensitive local app data where application-level encryption is warranted.
- Use authenticated encryption (for example AES-GCM) with a unique nonce per encryption operation.
- Never hardcode keys, commit keys, store keys beside ciphertext, or log plaintext secrets.
- Define key rotation, backup, device migration, and recovery behavior before encrypting data that users expect to recover across devices.
- Avoid encrypting public fields or low-sensitivity data in ways that break legitimate search and access controls.

### End-to-end encryption
- Private messages, if introduced, should use a reviewed E2EE protocol and audited libraries.
- The server should store ciphertext and only the minimum routing metadata required.
- Do not invent a home-grown messaging cryptographic protocol.
- Do not claim E2EE until key exchange, multi-device behavior, recovery, attachment handling, and security testing are implemented.

## Authorization and backend rules

- Default deny: every new Firestore collection needs an explicit access policy.
- Enforce ownership, field allowlists, field types, size limits, and immutable fields in security rules or trusted server code.
- Clients must never assign roles, moderation status, admin claims, or privileged counters.
- Use trusted server-side atomic operations for globally unique usernames, follow-request transitions, moderation, and other privileged mutations.
- Keep public profile data physically/logically separate from private account documents.
- Keep media extraction and playback independent of Firebase availability.

## Data minimization and user control

- Do not upload contacts.
- Do not sync watch history or recommendation signals without clear user consent.
- Collect only fields required for a defined feature.
- Define retention and deletion behavior for every new data domain.
- Provide understandable privacy controls and avoid opt-in choices hidden in unrelated screens.
- Avoid placing personal data in analytics, crash reports, debug logs, or notifications unless strictly necessary.

## Implementation sequence

1. Audit existing local storage, Firestore documents, logs, and sync paths for sensitive data.
2. Add privacy settings and a separate public profile model with strict rules.
3. Implement username reservation/search through a trusted atomic operation; do not expose email/phone lookup.
4. Add social graph and creator features with private-account, follow-request, block, and report semantics.
5. Add opt-in cloud sync for sensitive personal activity.
6. Add application-level local encryption after inventorying data and defining migration/recovery behavior.
7. Implement E2EE only as a separately reviewed messaging project.

## Verification gate

A feature is not privacy-complete merely because the UI hides a field. Verify Firestore rules with emulator tests, inspect API payloads and logs, test cross-account access, test private-profile discovery, and test data deletion/retention. Do not claim encryption or privacy guarantees that have not been tested.
