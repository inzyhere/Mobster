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

## Updated candidate: RootEncoder 2.8.2
Upstream release 2.8.2 (commit dffd9570d20233a84170b9a3e0baee4525b71752) adds explicit hostname verification but defaults it off. Java socket path supports endpointIdentificationAlgorithm HTTPS and startHandshake. Direct RTMP command logs include sensitive AMF data; setLogs(false) only controls sender logs. tools/prepare_rootencoder_candidate.py validates a clean exact checkout, defaults TLS hostname verification on, rejects disabling it on the Java secure socket, closes on handshake failure, redacts Command.toString data and removes direct single-line logs in three reviewed RTMP classes. This is a source preparation tool, not a built/approved dependency; additional callback, logging, trust-manager, transport integration and runtime audits are required. No checkout fetched, patch executed or library built.

The guarded MediaMTX pilot now supports TLS-only loopback RTMPS and uses the correct RTMPS connection kick endpoint. Separate compose.live-guarded-tls.yaml mounts operator-provided test certificate/key read-only. Set MOBSTER_LIVE_PUBLISHER_TLS_ENABLED=true before generating the existing guarded config, use a certificate trusted by the test client with matching hostname, and supply MOBSTER_LIVE_TLS_CERT_DIR containing server.crt and server.key. Keep all ports local. No actual camera or microphone encoding integration, no public TLS edge and no runtime rehearsal. Do not use production secrets.

## Experimental Android publisher adapter
Separate optional source set with direct RootEncoder 2.8.2-mobster-1 API calls, explicit Camera/Mic permission and Start confirmation, H264 640x480 24fps 800kbps, AAC mono 32kHz 64kbps, Java RTMPS hostname verification enabled, no automatic reconnect, in-memory credentials, foreground/surface/account/expiry stop. Default build selects unavailable stub; release validation rejects experimental builds. Backend native_camera mode requires MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED=true and exact MOBSTER_NATIVE_CAMERA_ROOM_ID before rotating a credential. Existing external encoder grants unchanged. Stop is local, not immediate server revocation; server lease and trusted activity govern status. No self-reported live state.

Operator prerequisites: prepare clean pinned upstream source with existing script (now sets version 2.8.2-mobster-1), independently audit logs/TLS and build/publish all upstream module artifacts and metadata into a dedicated reviewed local Maven repository. Pass -PMOBSTER_EXPERIMENTAL_CAMERA_PUBLISHER=true -PMOBSTER_ENCODER_REPOSITORY=/absolute/reviewed/repository -PMOBSTER_LIVE_RTMPS_ORIGIN=rtmps://authorized-test-host:1936 to a debug build only. No JitPack fallback. The local repository is an operator trust boundary, not cryptographically attested by this build. The source adapter is uncompiled, upstream hardening unexecuted, actual RTMPS host unreachable until configured. Do not enable until certificate-negative tests, secret-free logs, shutdown and actual media moderation have been verified. No production use.

## Integration follow-up
Explicit Stop now shuts down local capture first, then attempts exact-credential revocation while the screen remains active. It cannot revoke a replacement credential. Closing/backgrounding or cancelling an in-flight grant request still relies on the bounded lease and observer. No automatic background network operation is introduced.

## Owner-only combined pilot packaging

When the experimental camera publisher is explicitly selected, the debug source variant is non-debuggable and unsigned by default. The owner-only private test workflow signs it with the already registered owner certificate, verifies its package, actual signer and non-debuggable manifest, and delivers the direct APK privately. The production release gate still rejects the experimental encoder. Do not publish this test candidate. The protected WSS media service remains a private rehearsal until explicit guarded owner/viewer configuration and actual physical device verification.
