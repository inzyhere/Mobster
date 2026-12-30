# Separate Admin domain and APK association

The exact native operator RP is `admin.mobster.online`. Configure the existing
service's HTTPS custom hostname, retaining consumer hostnames and onrender.com.
No additional paid service is needed if the workspace has an included hostname.
Do not treat TLS/DNS verification or Digital Asset Links as user authorization.

Set the following independent public configuration only after the owner verifies
the dedicated release signing certificate and consumer RP trust remains distinct:

- `MOBSTER_OPERATOR_RP_ID=admin.mobster.online`
- `MOBSTER_OPERATOR_CERT_SHA256` = one canonical colon-delimited SHA-256 certificate fingerprint
- `MOBSTER_OPERATOR_ANDROID_ORIGIN` = `android:apk-key-hash:` plus the unpadded base64url digest of the same certificate
- `MOBSTER_OPERATOR_ASSOCIATION_READY=true` after the exact binding is reviewed

Digital Asset Links are served on the exact Admin hostname at
`/.well-known/assetlinks.json`, directly as JSON, without redirects or database
reads. The Admin association authorizes only `online.mobster.admin` and
`delegate_permission/common.get_login_creds`. The consumer association remains
unchanged. A missing/mismatched/shared certificate, disabled flag or invalid
RP is fail-closed. Admin API routes are admitted only on the dedicated host;
ordinary consumer routes are not admitted on it. A request Host is not proof of
identity or authority. The operator server still independently verifies its
separate session, device signatures, passkey, authenticator and exact action.

`MOBSTER_OPERATOR_AUTH_READY` remains false until schema, runtime grants,
independent factor keyring and custody, actual physical credential ceremony,
offline owner registration, recovery and restricted end-to-end readiness are
verified. Never transmit keystore passwords, private keys or TOTP seeds in chat,
repository, CI, or logs. Do not hardcode the owner's real fingerprint or device
binding into the public repository. The association may be verified before
activating any operator authority. No deployment is implicit in this source change.
