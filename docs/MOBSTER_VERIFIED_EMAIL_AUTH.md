# Verified contact email and username authentication

Status: implementation in progress on `feature/mobster-account-auth-cloud-data`

## Decision

Mobster must keep the public username/password experience while adding a real, verified contact email to each account. The contact email is private account data; it is never copied to `publicProfiles`, username reservations, logs, analytics, or client-readable lookup responses.

Do **not** implement a callable that returns a user's contact email from a username. That would turn username discovery into an email-harvesting endpoint. Do not use the synthetic `@auth.mobster.app` alias as a deliverable address or as proof of email ownership.

## Authentication boundary

Firebase Phone Auth remains the canonical account identity and UID. Google sign-in remains an optional linked provider. A verified contact email is a separate account-security attribute used for recovery notices and Firebase SMS MFA eligibility.

The current username/password implementation uses Firebase Email/Password with a deterministic synthetic email alias. Firebase has only one Email/Password identity per Firebase user, so simply linking a second real email/password credential would replace or conflict with the username alias. Returning the real email to the Android client to call `signInWithEmailAndPassword` is also rejected because it exposes private contact data before authentication.

Therefore, username/password must be migrated to a server-mediated credential exchange before removing the alias:
1. A user who is already authenticated with the canonical phone or Google identity adds a contact email.
2. Firebase sends an email verification message. The client must refresh the Firebase user and confirm `emailVerified == true`; a client-supplied boolean or unverified token claim is never accepted.
3. The backend binds the verified email to the authenticated UID after verifying the Firebase ID token and enforcing uniqueness transactionally. The email is stored only in a private UID-scoped document.
4. Username/password login is verified server-side against a dedicated password credential record, then exchanged for a Firebase custom token for the existing canonical UID. The public API never returns the contact email or the internal Firebase alias.
5. Password credential records use a modern password KDF with per-account salt and parameters stored alongside the hash; comparisons are constant-time. Add IP/account-based throttling, generic failure responses, abuse monitoring, and lockout/backoff. Never log passwords, hashes, tokens, or email addresses.
6. Existing alias-based accounts remain usable until the user explicitly verifies a real email and enrolls the server-mediated credential. Never bulk-copy or attempt to recover Firebase password hashes. Once a real email is verified, Firebase Auth's single email field changes to that address; the old synthetic alias is no longer a valid sign-in address. The server credential preserves the same UID and username/password experience.
7. Password reset continues to require the existing verified phone challenge. After phone verification, the backend password verifier is rotated for migrated accounts; legacy accounts continue to update their existing Firebase password. A contact email does not silently become a password-reset authority.
8. Account deletion removes the private email binding, normalized lookup reservation, password credential record, account-linked rate-limit state and verification workflow data. Username changes update the credential's username index in the same Firestore transaction as the username reservation and public profile, without changing the UID.

## Data model and privacy

- `users/{uid}/private/contact`: private contact email, normalized lookup key, verification timestamp, and schema version. Reads/writes are backend-only. The legacy `users/{uid}.email` root field is deliberately blanked during profile sync.
- `usernameReservations/{normalizedUsername}`: existing UID reservation remains backend-only.
- `usernameLoginCredentials/{uid}`: password KDF metadata and hash; backend-only. Never readable by clients.
- `usernameLoginIndex/{normalizedUsername}`: normalized username-to-UID index; backend-only. No email is stored in this index.
- `contactEmailReservations/{sha256(normalizedEmail)}`: UID reservation; backend-only. Store a keyed digest instead of the raw address in the reservation document.
- `usernameLoginRateLimits/{key}`: backend-only, bounded and expiring throttling state. Account and account/IP buckets carry the UID for deletion cleanup; IP-only buckets store only a digest. A scheduled function removes expired records daily. Do not store raw IP addresses.

Do not place contact email, password material, or email lookup values in public profile documents, Firestore client-readable collections, analytics events, crash messages, or UI diagnostics. A successful authenticated account settings screen may display the signed-in user's own email, with a clear verified/unverified state.

## Android frontend scope

The account experience must be implemented in the existing Mobster visual system, not as a new dashboard or generic web form:

- Registration/setup: collect contact email alongside display name, username and password; explain that the email is private and must be verified. Keep phone OTP as the account identity step.
- Verification: show a pending state, resend action with cooldown, refresh/check status, change-email action, and clear failure/retry states. Do not mark the email verified merely because a send operation succeeded.
- Account settings / Me: show the masked contact email and verification state; allow changing it only after recent authentication and verify the replacement before swapping the binding.
- Username/password login: keep the username field and password field. Send credentials over TLS to the Mobster API exchange endpoint; sign in with the returned Firebase custom token. Do not show or prefill the contact email. Legacy accounts without a server credential continue through the old Firebase alias flow until they migrate.
- Google and phone OTP: retain existing flows and link them to the same UID. Handle provider collisions without automatic account merging.
- MFA: expose enrollment only when Firebase reports a genuinely verified email and the account has a recent-authenticated session. The server refuses to issue custom tokens for accounts with enrolled Firebase MFA factors, because custom-token sign-in does not trigger Firebase's normal MFA challenge. Android directs those users to phone or Google sign-in. This is a deliberate security guard, but it means username/password sign-in is not yet fully compatible with enrolled MFA; do not claim otherwise. A Firebase-native MFA-compatible username flow is still required.
- Recovery: preserve phone OTP recovery. Never imply that contact-email verification alone resets a password.

All fields, buttons, resend controls, loading indicators, validation, error states, keyboard behavior, TalkBack labels, narrow-screen layouts, and light/dark appearances must be functional. Preserve Palette 01 and the existing navigation and spacing tokens.

## Rollout and migration

1. Implement private contact-email binding, uniqueness reservations, verified-token checks, and server-only Firestore rules. (Implemented; automated tests added, not yet run.)
2. Implement Android registration, verification-pending, contact-email settings, existing-account migration, username login, and password recovery synchronization. (Implemented in the current branch; not yet build-verified.)
3. Implement scrypt-based server credential enrollment/exchange, account/IP throttling, custom-token issuance, and username-index updates inside the username-claim transaction. (Implemented; automated tests added, not yet run.)
4. Keep legacy alias sign-in for accounts that have not migrated. Migrate only after explicit verified-email ownership and credential enrollment. Never infer ownership from legacy profile fields.
5. Keep the custom-token MFA guard. Complete a Firebase-native MFA-compatible username flow before enabling username/password exchange for MFA-enrolled accounts.
6. Complete remaining deployment/privacy documentation and validate account-deletion cleanup, email change collisions, provider linking, and process-death recovery.
7. Only after implementation is complete, run backend tests, Firebase emulator tests, Android unit/UI tests, lint, and a full debug build. Test real OTP/email delivery and MFA on controlled physical devices before production rollout.

## Current branch caveat

The branch now contains the backend service, API routes, Firestore restrictions, account cleanup, Android registration/settings/login integration, and automated test cases. These changes are committed but have not yet been run through the test suite or Android build. Firebase deployment, scheduled cleanup deployment, and real email/OTP delivery have not been verified. Username/password sign-in for accounts with enrolled Firebase MFA remains intentionally blocked until a native second-factor-compatible flow is implemented.
