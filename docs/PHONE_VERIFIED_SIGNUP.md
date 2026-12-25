# Phone-verified signup (review source; rollout not active)

Registration steps: receive a one-time SMS on the chosen E.164 mobile number;
verify the six-digit server-generated code; choose an available username;
optionally crop and preview a profile-photo draft; create a passkey (or choose
password credentials). Normal passkey/password sign-in does not ask for SMS.
A successful verification is not login, password reset, or account recovery.

## Rollout and transport

There is no SMS delivery provider embedded in this code, no Firebase phone
authentication, and no provisioned carrier gateway. SMS delivery is not free
or unlimited simply because generation and verification are self-hosted.
Production activation requires a verified, authorized carrier/SMS transport
implementing the following simple HTTPS contract. The proposed `sms.mobster.online`
may be an independently hosted Mobster gateway, but a domain and gateway code
do not provide free SMS carrier access (no gateway or DNS has been deployed).
- POST JSON `{"to":"+<E.164 number>","message":"<server-generated SMS>"}`
- Bearer authorization; direct HTTP 2xx with JSON `{"accepted":true}` means
  accepted for delivery (not verified). No redirect or retry in the adapter.

Required server secrets/configuration:
- `MOBSTER_REQUIRE_PHONE_SIGNUP=true` activates the gate. When true without the
  remaining configuration, new account creation fails closed; logins continue.
- `MOBSTER_SIGNUP_SECRET_HEX`: at least 32 bytes from a secure random source as
  hex; dedicated stable secret, securely backed up. Do not rotate casually
  because phone HMAC uniqueness depends on it.
- `MOBSTER_SMS_GATEWAY_URL`: explicitly trusted HTTPS endpoint.
- `MOBSTER_SMS_GATEWAY_TOKEN`: dedicated bearer credential, not a public key.
- `MOBSTER_SMS_DAILY_LIMIT`: explicit maximum daily SMS attempts matching the
  authorized transport and actual budget.
- `MOBSTER_SMS_APP_HASH`: actual 11-character SMS Retriever hash computed from
  application ID and actual signing certificate bytes (not just the SHA-256
  certificate fingerprint) of the intended APK, using the official Google
  SMS Retriever hash derivation; never from
  a client request.

Migration 097 must be reviewed and applied to an isolated DB first. Then
verify actual delivery, Android auto-read on the owner-signed APK, manual
fallback, concurrency, race and abuse tests, and existing account migration
before enabling production. No real message was sent, migration applied, or
delivery vendor provisioned by this change. Activating the gate before an
authorized transport is configured blocks new signups intentionally.
The new app wizard requires the gate and working SMS delivery, not an
ungated route. Existing accounts retain their previous identity and need no
retroactive phone number. The optional account migration route accepts only
already mapped legacy users when the gate is on. OTP never grants an old
account to someone holding a recycled number.

## Security and privacy

- CSPRNG six-digit OTP, 5-minute expiry, five attempts, invalidation on resend.
- 60-second resend cooldown, three attempts per number per day, explicit
  aggregate daily budget and per-IP rate policy. Reservations are charged
  before sending; parallel requests cannot bypass the global budget.
- No raw number or OTP in the database; independent HMAC contexts protect
  hashed number identity and OTP. The transport necessarily receives them.
- A randomly generated 256-bit short-lived signup ticket is returned only
  after SMS proof, stored as SHA-256 digest, expires in 15 minutes, and is
  consumed atomically with account+credential creation.
- Passkey challenges bind to the same ticket; password signup also requires
  one. Database unique constraint on phone HMAC prevents racing independent
  tickets from creating two accounts. No raw phone is exposed publicly.
- Username uniqueness is enforced by DB; client availability check is only
  advisory. Existing logins do not require mobile verification.
- SMS Retriever is optional Play Services functionality for app-specific SMS
  receipt, not a phone verification provider. It does not request READ_SMS
  or RECEIVE_SMS permission. App message includes active challenge reference
  and real app hash; stale codes cannot auto-submit. Manual entry always works
  if an actual SMS arrived.
- Crop/preview works via Android content picker. After account creation an
  explicitly selected image is uploaded to an authenticated owner-only draft
  endpoint. Server re-decodes and re-encodes to a bounded 256×256 JPEG
  (≤32 KiB, EXIF/GPS discarded). One private draft per phone-verified account,
  stored in existing Neon Postgres to ensure atomic FK cleanup on account
  deletion rather than orphaned object storage; drafts expire in 30 days
  (reads reject expiration, subsequent uploads clear expired rows). Client
  retains an app-private local draft on upload failure for retry/remove. The
  current avatar API only accepts an approved owned catalogue image. The
  separate moderation-to-public-avatar promotion path remains required; these
  drafts are neither public nor approved and UI labels distinguish them.
  Do not require Creator BYOS or publish an onboarding photo as a feed post.

## Verification

Python standard-library simulated gateway and scripted cursor tests in
`backend/tests/test_phone_signup.py` exercise no plaintext persistence,
SMS formatting and 140-byte length, throttle, attempts, token digest,
ticket matching, duplicate claim rejection and failed-delivery invalidation.
These tests do not substitute for real PostgreSQL concurrency tests,
a real SMS delivery, Android instrumentation, or APK compile/lint.
