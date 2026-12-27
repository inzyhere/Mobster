# Temporary verified-email onboarding

This source-only change replaces mobile verification in the new Android signup wizard. Existing passkey/password sign-ins and optional recovery email are unchanged. Email verification is not a recovery credential and does not prove a unique person: separate mailboxes/aliases can still create separate accounts.

## Rollout

Do not activate until migration 103, private sender configuration, and a real-device email delivery test are ready. Existing deployed behavior is unchanged until `MOBSTER_REQUIRE_EMAIL_SIGNUP=true`. When enabled, email supersedes the old phone gate; missing or invalid configuration returns a retryable unavailable response for new signup without affecting existing logins.

Configure only server-side:
- `MOBSTER_REQUIRE_EMAIL_SIGNUP=true` (explicit rollout).
- `MOBSTER_EMAIL_SIGNUP_SECRET_HEX`: stable separate random secret, at least 32 decoded bytes. Rotation changes identity hashes, so plan separately.
- `MOBSTER_SIGNUP_RESEND_KEY`: app-owned, domain-scoped sending-only API key.
- `MOBSTER_SIGNUP_EMAIL_FROM`: verified sender on mobster.online or a subdomain such as verify@auth.mobster.online.
- `MOBSTER_EMAIL_DAILY_LIMIT`: 1–90 reservations in a rolling 24-hour window; no paid transport provisioned. Verify provider account is on its free tier, has no paid overage, and is not shared with other sends. [Resend pricing](https://resend.com/pricing) currently lists 3,000/month and 100/day.

No provider account or DNS changes are performed by this source change. Configure verified domain, SPF/DKIM and sender in the provider first; do not use personal Gmail or expose any credentials in an APK or repository.

## API

Unauthenticated:
- `POST /auth/signup/email/send`: {email, requestId} (new UUID v4 per send).
- `POST /auth/signup/email/verify`: {requestId, code} (six digits), returns opaque signupTicket.
- `POST /auth/usernames/availability`: {username, signupTicket} when email gate enabled; signed-in users continue checking usernames without a signup ticket.
- Existing `POST /auth/accounts` and `POST /auth/passkeys/signup/verify` retain signupTicket, including the separate password path.

Codes expire in five minutes with five attempts, resend cooldown 60 seconds and at most three deliveries per normalized mailbox per rolling day. A 15-minute ticket is single-use, bound to the passkey challenge or password account transaction. Unique email HMAC binding prevents concurrent creation of two accounts with the same canonical email. Raw email/OTP is not persisted by Mobster. Canonical identity lowercases and normalizes known Gmail aliases; other mailbox aliases remain possible. Two-day challenge cleanup happens on subsequent successful reservations. The provider necessarily receives the actual address and OTP; disclose delivery-provider processing in privacy notice. Existing accounts are not backfilled or forced to verify.

Legacy phone endpoints cannot satisfy the email gate. Firebase compatibility cannot create fresh accounts while the gate is active. Deployed V1 web UI only supports existing-account sign-in; web passkey authentication is unchanged.

## Validation before release

Run targeted tests, apply migration to disposable PostgreSQL, test legitimate and duplicate email signups, code retry/failure, passkey challenge mismatches, existing logins and device delivery, then verify no raw address/code in logs or telemetry. Keep signup gate disabled until staged provider and migration validation pass.
