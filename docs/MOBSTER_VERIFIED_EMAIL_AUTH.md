# Verified contact email and username authentication

Status: implementation decision for `feature/mobster-account-auth-cloud-data`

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
6. Existing alias-based accounts remain usable during migration. An authenticated user must re-enter their password to enroll the server-mediated credential. Do not bulk-copy or attempt to recover Firebase password hashes. Do not remove the alias until the new credential has been successfully enrolled and a rollback window has elapsed.
7. Password reset continues to require the existing verified phone challenge until a separate, explicitly designed email-recovery flow is implemented. A contact email does not silently become a password-reset authority.
8. Account deletion removes the private email binding, normalized lookup reservation, password credential record, rate-limit state and verification workflow data. Username changes must update the credential's username index atomically without changing the UID.

## Data model and privacy

- `users/{uid}/private/contact`: private contact email, normalized lookup key, verification timestamp, and schema version. Reads/writes are backend-only.
- `usernameReservations/{normalizedUsername}`: existing UID reservation remains backend-only.
- `usernameLoginCredentials/{uid}`: password KDF metadata and hash; backend-only. Never readable by clients.
- `contactEmailReservations/{sha256(normalizedEmail)}`: UID reservation; backend-only. Store a keyed digest instead of the raw address in the reservation document.
- `usernameLoginRateLimits/{key}`: backend-only, bounded and expiring throttling state. Do not store raw IP addresses longer than operationally necessary; use a keyed digest.

Do not place contact email, password material, or email lookup values in public profile documents, Firestore client-readable collections, analytics events, crash messages, or UI diagnostics. A successful authenticated account settings screen may display the signed-in user's own email, with a clear verified/unverified state.

## Android frontend scope

The account experience must be implemented in the existing Mobster visual system, not as a new dashboard or generic web form:

- Registration/setup: collect contact email alongside display name, username and password; explain that the email is private and must be verified. Keep phone OTP as the account identity step.
- Verification: show a pending state, resend action with cooldown, refresh/check status, change-email action, and clear failure/retry states. Do not mark the email verified merely because a send operation succeeded.
- Account settings / Me: show the masked contact email and verification state; allow changing it only after recent authentication and verify the replacement before swapping the binding.
- Username/password login: keep the username field and password field. Send credentials over TLS to the authenticated Mobster API exchange endpoint; sign in with the returned Firebase custom token. Do not show or prefill the contact email.
- Google and phone OTP: retain existing flows and link them to the same UID. Handle provider collisions without automatic account merging.
- MFA: expose enrollment only when Firebase reports a genuinely verified email and the account has a recent-authenticated session. Keep the existing enrollment safeguard until this is true.
- Recovery: preserve phone OTP recovery. Never imply that contact-email verification alone resets a password.

All fields, buttons, resend controls, loading indicators, validation, error states, keyboard behavior, TalkBack labels, narrow-screen layouts, and light/dark appearances must be functional. Preserve Palette 01 and the existing navigation and spacing tokens.

## Rollout and migration

1. Add private contact-email binding and verification endpoints; add emulator-backed tests for ownership, uniqueness races, unverified tokens, account deletion, and provider collisions.
2. Add the Android registration, verification and account-settings UI, including process-death restoration of verification state without persisting OTPs or secrets.
3. Add server-mediated username/password credential enrollment and login exchange, rate limiting, and custom-token issuance. Keep the existing alias login as a fallback during staged migration.
4. Migrate existing users only when they next authenticate and explicitly enroll. Never infer ownership of a contact email from a legacy profile field.
5. Enable MFA enrollment for users with a verified Firebase email; retain the client and backend safeguards for everyone else.
6. Update Firestore rules, account deletion cleanup, privacy disclosures, support documentation, and deployment instructions.
7. Only after implementation is complete, run backend tests, Firebase emulator tests, Android unit/UI tests, lint, and a full debug build. Test real OTP/email delivery and MFA on controlled physical devices before production rollout.

## Current branch caveat

This document records the safe implementation contract. It does not claim that these endpoints, credential exchange, UI, migrations, or Firebase deployment have already been implemented. The existing synthetic-alias flow and MFA safeguard must remain in place until the complete replacement is merged and verified.
