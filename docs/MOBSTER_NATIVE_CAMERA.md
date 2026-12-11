# Android native camera publisher integration gate

## Implemented

Live Studio > room > Camera preview uses AndroidX CameraX 1.4.2 (Google Maven), front/rear selection, explicit CAMERA permission and separate Start preview action. Only a Preview use case is bound to the current lifecycle. Camera is released on stop, dismissal, account change, backgrounding, permission loss or room expiry. No microphone, recording, frames uploaded or grant issuance occurs in this mode. No camera foreground service or new public API.

## Encoder choice and security blocker

Reviewed Apache-2.0 RootEncoder 2.6.7 for H.264/AAC RTMP publishing. Its Java TLS socket implementation constructs a TLS socket without explicitly setting endpoint identification or checking the expected hostname; Ktor variant does not explicitly configure serverName. Do not send publisher grants or camera data using this path until endpoint verification has been established. In addition, MediaMTX uses RTMP query user/pass, which requires redaction from client/server logs. No JitPack dependency added. References:
- https://github.com/pedroSG94/RootEncoder/blob/2.6.7/common/src/main/java/com/pedro/common/socket/java/TcpStreamSocketJava.kt
- https://github.com/pedroSG94/RootEncoder/blob/2.6.7/common/src/main/java/com/pedro/common/socket/ktor/TcpStreamSocketKtor.kt
- https://developer.android.com/media/camera/camerax/preview

## Next integration requirements

Use an audited pinned transport release/fork with standard platform trust AND hostname verification on the actual media socket, never a trust-all manager or separate HTTPS preflight. A configured trusted RTMPS origin and exact room path only; no arbitrary destination or cleartext fallback. Backend opt-in scoped to the configured pilot room. Request publish grant only after explicit Start and both required runtime permissions; cap H.264/AAC encoding and reconnect only on explicit action. Existing grant max 600s means long sessions require a safe server-side lease renewal design or deliberate reconnect. Preserve trusted ingest observer as the only source of broadcast state; client transport connected is not proof of live. Stop all capture/transport on owner or lifecycle loss; do not auto-restart after backgrounding. Revocation and native expiry remain server-enforced. No camera media moderation or production TLS media host currently deployed.

Verify dependency resolution and camera preview on device; then actual RTMPS certificate mismatch/expiry rejection, secret-free logs, owner isolation, camera/mic shutdown, publish expiry/revoke and real HLS delivery on an authorized nonproduction media host. No compile, deployment or tests performed.
