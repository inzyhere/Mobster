# Native Live media-plane pilot (MediaMTX 1.22.1)

This opt-in **local, single-room** pilot reuses the open-source MediaMTX media server rather than implementing an encoder, RTMP server or HLS muxer. Verified reference: [MediaMTX v1.22.1 API schema](https://github.com/bluenviron/mediamtx/blob/v1.22.1/api/openapi.yaml) and [configuration](https://github.com/bluenviron/mediamtx/blob/v1.22.1/mediamtx.yml). No deployment or paid service is configured.

## Boundaries

- Local loopback RTMP publisher, private HLS preview and private control API. All three bind to loopback on the host; no public ports or anonymous credentials. One exact room UUID; separate publisher, preview and observer passwords, no overriding an active publisher, no recording; two readers maximum. Do not expose this plaintext loopback pilot to the internet.
- An observer polls the fixed local MediaMTX control API every 10 seconds. Requires an online, available RTMP publisher, H.264 video, optional AAC, same source ID across two observations and growing inbound-byte count. This is transport activity evidence, not frame decoding, content moderation or proof of authorized content.
- Only after evidence does it send the existing trusted start/heartbeat event to the configured HTTPS Mobster API. No redirect following, no credentials in logs or URL, bounded response and timeout. Stalls, disconnects or errors stop heartbeat renewal; backend freshness expiry hides the room. Owner ends the room explicitly. Restart may try heartbeat after a start conflict; DB validates state and monotonic sequence.
- Public viewer authorization, manifest/segment delivery, creator-facing stream-key issuance/revocation and moderation of actual live media remain unimplemented. The private preview is operator-only and not a Mobster playback grant.

## Local rehearsal (not production)

Prerequisites: approved test room in a migrated nonproduction backend, separately enabled control plane, configured server-only ingest token, Docker Compose on an authorized host. Do not use production credentials or apply migrations via this pilot. Set environment variables MOBSTER_LIVE_PILOT_ENABLED=true, MOBSTER_LIVE_ROOM_ID (canonical UUID), MOBSTER_LIVE_PUBLISH_PASSWORD, MOBSTER_LIVE_PREVIEW_PASSWORD, MOBSTER_LIVE_OBSERVER_PASSWORD (distinct strong URL-safe secrets), MOBSTER_NATIVE_LIVE_INGEST_TOKEN and MOBSTER_LIVE_CONTROL_ORIGIN (HTTPS test API origin). Supply secrets through a local secret manager or protected environment, not shell history, repository or screenshots.

From repository root, generate the config (exclusive private file creation), then start the optional local container:
```sh
python -m backend.mobster.live_media_pilot config deploy/selfhost/live.generated.yml
docker compose -f deploy/selfhost/compose.live-pilot.yaml up -d
python -m backend.mobster.live_media_pilot observe
```
Use a locally configured RTMP encoder (e.g. OBS) with the exact room path and publisher credential, H.264/AAC. The local HLS preview path is /ROOM_UUID/index.m3u8, with the separate preview credential. Validate with an authorized local HLS player; never publish the preview credential to users. Stop with compose down; remove the generated config securely and rotate test credentials. No automatic service start, no live stream test or container pull performed in this checkpoint.

## Next

Implement revocable room-scoped publisher grants, trusted ingest authorization at the media edge and viewer HLS access controls covering every manifest/segment, before any public deployment. Existing Render free HTTP API and Neon are not a live media data plane; hosting bandwidth and encoder resources must be budgeted separately.

## Authorization follow-up
The backend now has opt-in grant issue/revoke and trusted edge authorization routes (migration 037). This local pilot still uses its separate operator credentials; do not expose it publicly or treat the grant API as enforcement. A protected HLS edge must authorize every request and periodically revalidate active publisher connections before public use.

## Protected viewer path
An optional separate local HLS edge now consumes viewer grants for every HLS resource; see MOBSTER_PROTECTED_HLS.md. Do not expose the private MediaMTX preview. Publisher grants still require media-edge enforcement and connection lease handling.

## Grant-enforced publisher alternative
Use the separate guarded pilot described in MOBSTER_LIVE_PUBLISHER_GUARD.md for backend grant admission and watchdog enforcement. Static pilot remains operator-only and must not run simultaneously.
