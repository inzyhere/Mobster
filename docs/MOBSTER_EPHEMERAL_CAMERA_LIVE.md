# Ephemeral camera Live
Mobile flow: Create → Go live → title and rights confirmation → camera/microphone permission → local preview → explicit Go live confirmation → trusted ingest confirms media → Finish. This follows the [official YouTube Android creation flow](https://support.google.com/youtube/answer/9228390?hl=en), except Mobster intentionally creates no video archive or highlights. Music and video uploads are independent.

## Source and deployment boundaries
The live camera session creates private, non-catalogue metadata (source_type live_session) and one native_live_room. It does not create an upload, asset location, recording, thumbnail or published video. Owner finish, cancellation, trusted ingest end or bounded stale/expiry reaper terminalize the room, tombstone metadata and revoke grants in the database. Metadata remains private for room/audit integrity; it is not a replay. The existing MediaMTX config disables recording and playback, uses bounded HLS windows (7 two-second segments), and denies media access after lease/state changes. A network client may still possess already received bytes; no claim of deleting them remotely is made.

Production broad creation is not enabled. The existing media transport is a single-room loopback TLS pilot, not a public scalable broadcast service. The source requires all existing safe media/control and grant gates plus MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED=true, MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED=true, validated MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS=1–20, MOBSTER_NATIVE_EPHEMERAL_OWNER_ID and MOBSTER_NATIVE_EPHEMERAL_VIEWER_IDS (1–20 explicit viewer UUIDs). Configure MOBSTER_LIVE_ROOM_ID, MOBSTER_NATIVE_CAMERA_ROOM_ID and MOBSTER_NATIVE_LIVE_HLS_ROOM_ID to the same unique, never-reused room ID in the authorized rehearsal environment. Camera-capable test build requires the existing opt-in encoder and explicit TLS/HLS endpoints. The Android client never embeds a server secret. The guard and control must use matching nonsecret pilot configuration; public exposure, moderation infrastructure, media-edge reachability and multi-room provisioning remain unverified. New creator sessions require a new operator-authorized room slot. Do not enable production flags or expose raw MediaMTX ports as a workaround.

The source migration 101 and normal worker reaper must be applied/exercised on a disposable database before rollout. The live service requires an authorized host with network, compute and bandwidth capacity: MediaMTX itself is open-source, not free hosting. No paid service or deployment is implied.

## Owner-only public-audience test rollout
`MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY=true` closes legacy catalogue scheduling and grants/discovery for every room except the explicitly authorized ephemeral camera slot. `MOBSTER_NATIVE_LIVE_PILOT_PUBLIC_VIEWERS=true` permits every signed-in active account to discover and request a revocable viewer grant for that single room; it does not grant publish privileges. Anonymous viewers remain denied, account blocks are respected, and the publisher must still explicitly start the camera session. The owner-only mode retains the 10-minute single-use room, protected HLS, and bounded media server byte/concurrency quotas. Disable public viewer mode to restore the explicit viewer allowlist. This is a bounded, opt-in test broadcast, not general multi-creator Live. The recording and replay prohibition is unchanged.

## Access, capacity and expiry (migration 111)

- A room is a metadata-only, one-broadcaster, single-use pilot slot. A new camera room cannot be created while its owner has another active camera session. Creation sets a two-minute startup deadline and ten-minute total lifetime. The trusted ingest observer alone can start or keep it alive; stale heartbeats deny viewing after 30 seconds, and cleanup terminalizes stale rooms independently of admission.
- Signed-in audience is the default. A creator can specify `audience: followers`; a private account always requires an approved follower, even for a nominal signed-in room. Owner-allowlisted rehearsal rooms additionally require an explicit database invite. Blocks and room bans are checked again on every media authorization.
- Viewer admission serializes on the room row and reserves an expiring lease per distinct authenticated account; multiple devices or grant rotations cannot create extra viewer seats. A grant is bound to the current native authentication session. Expiry, logout/revocation, follower removal and blocks deny media at the protected edge. Same-account rotation invalidates the old token without creating an additional seat.
- The application cap is an admission limit, not proof of free hosting or sufficient egress. Do not set the capacity verification flag based on unit tests, synthetic capacity estimates, or a successful publisher-only rehearsal. The operator must verify hard budget limits, concurrency and actual audience playback first.
- Camera publishing cannot create uploaded catalogue media. MediaMTX recording and playback/archive paths remain disabled, and `hlsDirectory` is explicitly empty so generated HLS segments remain transient memory buffers instead of persistent files. Ending a room revokes its credentials, leases and notices and removes discovery metadata immediately. Media disconnect/path cleanup must still be verified on the actual host; a cleanup request row is not an acknowledgment.
- Live follower notices are admitted only after trusted media start, current playback gate, current audience access and follow/block checks; ending a room removes those notices and pending jobs. No notification contains a replay.


## Bounded repeatable one-room scheduler (off by default)

The fixed UUID pilot remains unchanged unless the backend explicitly enables
`MOBSTER_NATIVE_LIVE_ROTATION_ENABLED=true`, the operator enables the `live`
database switch through a separate privileged account, all existing camera,
WSS, playback, audience and capacity proof gates pass, and an edge is running
in `MOBSTER_LIVE_WSS_MODE=rotating` with
`MOBSTER_LIVE_ROTATING_EDGE_ENABLED=true`. The trusted edge and ingest tokens
remain distinct; no public client receives either. The edge claims one fresh
UUID, starts one loopback-only MediaMTX child, confirms health, marks the
reserved slot ready, and refreshes a 30-second freshness lease. Only the
configured creator sees camera creation available when that slot is ready.
Existing Android WSS paths use the actual room UUID returned by creation;
no new client route is necessary.

For rotation require `MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS` = 1 or 2, and
explicit integer `MOBSTER_NATIVE_LIVE_ROTATION_MAX_SESSIONS_PER_MONTH` (1–20)
and `MOBSTER_NATIVE_LIVE_ROTATION_MONTHLY_BUDGET_BYTES` (416 MiB–8320 MiB).
A session reserves 416 MiB once, durably; the actual media body caps remain
96 MiB inbound and 256 MiB outbound, with a conservative overhead allowance.
The lower count/byte ceiling applies, no refunds even after early termination,
no room can cross the UTC month boundary (10-minute maximum). This is a
conservative application allocation, **not** measured Render billing, account
bandwidth or a zero-overage guarantee. Require host quota and actual device
verification before enabling capacity. The edge never writes video/audio,
recordings or replay files; all HLS segments remain process-memory buffers.

On terminal owner finish or server expiry, grants are revoked and the existing
edge cleanup request must be acknowledged by the exact owning worker only
after its child process exits. A subsequent poll then claims a distinct UUID.
An unadmitted expired prepared slot may be replaced by a new UUID; an admitted
room may never be taken over without the verified cleanup acknowledgement.
If the service crashes mid-room and loses its worker identity before ack, the
slot remains blocked for manual operator verification; do not clear a slot
merely to restore service. A lost cleanup receipt is retried by the same
worker without launching a second child. Kill switches stop new admission,
not owner finish or media cleanup. Free-tier sleeping can delay slot
preparation; dashboard truthfully reports unavailable until the edge is awake.

The canonical test-only CI runs the existing fixed pilot and two consecutive
automatically rotated room sessions against the same disposable local
PostgreSQL schema and actual restricted login; media plane is loopback
TLS WSS + RTMP + pinned MediaMTX + protected HLS, generated test pattern and
silent audio only. It verifies decoded audio/video, authorization, terminal
acknowledgement, no media files and budget exhaustion. Local runs without
the explicit disposable DSN simulate only the control fixture. Production
host budget, actual device camera, free-tier availability and general multi-room
concurrency are not established by these synthetic tests.
