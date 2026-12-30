# Operator authentication v1 draft contract

Source implementation only. `MOBSTER_OPERATOR_AUTH_READY` defaults off. No operator account, signing fingerprint, secret, private APK, deployment or production migration is implied by this contract. Admin client lives in the owner's private repository. Keep consumer authentication and operator sessions separate.

## Required server readiness

* Separately configured `MOBSTER_OPERATOR_RP_ID=admin.mobster.online`, `MOBSTER_OPERATOR_ANDROID_ORIGIN=android:apk-key-hash:<verified-admin-certificate-base64url>`, separate `MOBSTER_OPERATOR_FACTOR_KEYRING_JSON` and `MOBSTER_OPERATOR_FACTOR_ACTIVE_KEY_ID`. Key material must not overlap consumer keys. No literal secrets in code, docs, logs, APK, or CI output.
* Offline owner verified immutable subject, generation, operator-only credential public key and initial counter, device P-256 SPKI, encrypted operator TOTP. Owner authority is empty by default. Runtime must have SELECT only on `mobster_operator_authority`, INSERT only on `mobster_operator_audit`, no privileged role memberships; explicit least-privilege grants to runtime state tables. Provisioning/recovery and exact APK signing certificate association are not implemented by this draft.
* Gunicorn preserves trusted `RAW_URI`, matching `/v1` + resolved route. The ASGI adapter is not yet verified for operator raw targets. No consumer Bearer, cookie, Firebase or username fallback. Default-off and unsupported routes return 404.

## HTTP wire contract

All JSON is UTF-8, bounded 64 KiB, exact route without query for auth; failed or disabled auth returns generic 400/401/404/503. All responses no-store. Operator tokens are opaque random 32 bytes encoded unpadded base64url, never logged or put in URLs. Request header `Authorization: Operator <token>`, not `Bearer`. Refresh token only used on refresh challenge and rotation.

| Route (relative to `/v1`) | JSON / proof | Response |
|---|---|---|
| POST `/admin/auth/options` | `deviceId` (offline-provisioned UUID) | `challenge`, `accountId`, `deviceId`, `generation`, `contextSha256`, `publicKey`, `expiresInSeconds` |
| POST `/admin/auth/verify` | `challenge`, `credential` (WebAuthn response), `signature` (P-256 DER base64url), `code` (six digits) | operator audience, session ID, access/refresh pair and expiry |
| POST `/admin/auth/challenge` | Operator token; `kind` (`request`, `refresh`, `step_up`), `contextSha256` (base64url 32-byte hash, null for refresh) | server nonce with account/device/generation/session/context. Step-up also returns fresh `publicKey` options |
| POST `/admin/auth/refresh` | refresh token, signed challenge headers, `{}` | new access/refresh pair; device-proven reuse revokes family |
| POST `/admin/auth/step-up` | access token, signed challenge headers; `actionSha256`, `credential`, `code` | `receipt`, `expiresInSeconds` |
| GET `/admin/auth/session` | access token, signed challenge headers, no body | `audience`, `sessionId` |
| POST `/admin/auth/logout` | access token, signed challenge headers, `{}` | `loggedOut` |

Signed challenge headers: `X-Mobster-Operator-Challenge: <opaque>`, `X-Mobster-Operator-Signature: <DER base64url>`. `operator_proof.py` is the definitive encoding. Domain `Mobster operator proof v1` + NUL, followed by uint32 big-endian length-prefixed fields: account UUID 16 network-order bytes, generation uint64 big-endian, device UUID, ASCII kind, SHA256 of ASCII challenge token, context hash, session UUID or empty for login. P-256 `SHA256withECDSA` using the enrolled device's private key. Request context is SHA256 of `Mobster operator request v1` + NUL + length-framed ASCII uppercase method, full raw ASCII `/v1/...` request target, SHA256(exact transmitted body bytes). Server returns refresh and login context; sign exactly the returned context after validating its purpose/account/device/session. Step-up binds exact sensitive action request body including target revision. Each challenge and receipt is single-use. Future scoped mutations must consume action receipt in the same transactional write/audit; no generic CRUD by arbitrary SQL.

Five-minute access, 15-minute idle, eight-hour absolute. A fresh login revokes previous operator families. No recover-from-email-only, no provision from anonymous endpoint. Offline owner rotation and exact transport integration still require independent verification before activation. The device key belongs in Android Keystore and session tokens are memory-only. Do not persist seed, token, passkey assertion or challenge in app storage. No live admin account is configured in this source change.
