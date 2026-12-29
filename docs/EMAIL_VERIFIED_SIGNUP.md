# Temporary verified-email onboarding

This source-only change replaces mobile verification in the new Android signup wizard. Existing passkey/password sign-ins and optional recovery email are unchanged. Email verification is not a recovery credential and does not prove a unique person: separate mailboxes/aliases can still create separate accounts.

## Rollout

Do not activate until migration 103, private sender configuration, and a real-device email delivery test are ready. Existing deployed behavior is unchanged until `MOBSTER_REQUIRE_EMAIL_SIGNUP=true`. When enabled, email supersedes the old phone gate; missing or invalid configuration returns a retryable unavailable response for new signup without affecting existing logins.

Configure only server-side:
- `MOBSTER_REQUIRE_EMAIL_SIGNUP=true` (explicit rollout).
- `MOBSTER_EMAIL_SIGNUP_SECRET_HEX`: stable separate random secret, at least 32 decoded bytes. Rotation changes identity hashes, so plan separately.
- `MOBSTER_EMAIL_SIGNUP_PROVIDER`: `brevo` for the temporary sender; `resend` remains supported (the backward-compatible default when this variable is omitted).
- `MOBSTER_SIGNUP_BREVO_KEY`: app-owned Brevo API key, only when Brevo is selected.
- `MOBSTER_SIGNUP_RESEND_KEY`: app-owned, domain-scoped sending-only API key, only when Resend is selected.
- `MOBSTER_SIGNUP_EMAIL_FROM`: verified sender on mobster.online or a subdomain such as verify@auth.mobster.online.
- `MOBSTER_EMAIL_DAILY_LIMIT`: rolling 24-hour global reservation budget, including failed deliveries. Maximum 270 for Brevo (headroom below [300 free sends/day](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan)); 90 for Resend (headroom below [100/day and 3,000/month](https://resend.com/pricing)). Verify the account is free, has no paid overage, and is dedicated to this verification traffic before activation.

The provider is selected exclusively on the server. Both adapters implement the same HTTPS sender interface, using the [Brevo transactional API](https://developers.brevo.com/reference/send-transac-email) or Resend. No provider names, keys, provider settings or route changes are introduced on Android. Preserve the same signup secret, challenge/ticket tables, endpoint contracts and per-mailbox throttle when changing a sender. Unknown providers, missing credentials and over-budget configurations fail closed. No automatic retry or provider failover after an ambiguous delivery response, to avoid duplicate or delayed OTPs. Provider acceptance is not proof of inbox delivery.

Emitlo sponsorship is pending; its provider adapter requires verified API documentation and approved access. Implement that adapter on the backend once available; future switching will not require an Android rebuild. Firebase Auth's built-in verification is link-based and does not deliver a Mobster-generated six-digit email OTP, so it is not enabled for this purpose.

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

## Verification email presentation

Both server-side mail transports send a matching plain-text and branded HTML body with the subject `Your Mobster verification code`, a contiguous six-digit code on its own line (leading zeros intact), expiry and security guidance. The HTML code is selectable text, not an image, link, or scripted button. Mail clients may offer their own automatic copy-code shortcut, but Gmail does not document a supported OTP markup action in its [email action catalogue](https://developers.google.com/workspace/gmail/markup/overview). Detection is client-controlled; confirm it with a new delivered message in the actual Gmail Android app. The user can always select the code text. This presentation-only change needs no APK, new permissions, migration, or change to rate limits and OTP verification.
