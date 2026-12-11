# Grant-enforced publisher pilot

Separate opt-in Linux host-network MediaMTX 1.22.1 configuration, not an update to the static-credential rehearsal. All enabled listeners are loopback-only. It uses the upstream HTTP authentication callback contract and RTMP expiry timer (see [auth manager](https://github.com/bluenviron/mediamtx/blob/v1.22.1/internal/auth/manager.go), [RTMP connection](https://github.com/bluenviron/mediamtx/blob/v1.22.1/internal/servers/rtmp/conn.go), [API schema](https://github.com/bluenviron/mediamtx/blob/v1.22.1/api/openapi.yaml)).

On publish, callback checks exact room, RTMP protocol, connection UUID, publisher username and an existing backend publish grant. Only successful backend authorization admits the publisher; the response expireAt binds the native RTMP connection lifetime to the grant deadline (max ten minutes). Private HLS read and control API use separate local operator credentials. No anonymous or static publisher credential. The callback and watchdog share one process with at most eight in-memory admission records. Every ten seconds plus request latency, the observer checks the current RTMP source UUID against its admission and reauthorizes that grant. Unknown, expired, revoked or denied sources are kicked using the private MediaMTX API. No heartbeat is reported for a denied source. Incomplete/failed kicks are retried next poll; if the control API or guard process fails, disconnection is not immediate, but no new heartbeat is sent and the native admission expiry remains the hard backstop. Existing buffered media cannot be recalled. Grant rotation requires reconnect, not an in-place credential renewal.

Local rehearsal only: a migrated test backend with control/grants enabled, a scheduled test room, distinct protected environment secrets MOBSTER_LIVE_PREVIEW_PASSWORD, MOBSTER_LIVE_OBSERVER_PASSWORD, MOBSTER_LIVE_AUTH_CALLBACK_SECRET, MOBSTER_NATIVE_LIVE_EDGE_TOKEN, MOBSTER_NATIVE_LIVE_INGEST_TOKEN, MOBSTER_LIVE_ROOM_ID, MOBSTER_LIVE_CONTROL_ORIGIN, and MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED=true. Never use production credentials. Generate the config privately and run the guard in one terminal:

```sh
python -m backend.mobster.live_publisher_guard config deploy/selfhost/live.guarded.generated.yml
python -m backend.mobster.live_publisher_guard serve
```

In another terminal on the same authorized Linux host:
```sh
docker compose -f deploy/selfhost/compose.live-guarded.yaml up -d
```

Use a publisher grant issued by the test room owner and the MediaMTX RTMP publisher credential mechanism (username publisher, password grant). RTMP credentials may appear in its private connection query metadata; use only the local trusted environment, no access/debug logs or screenshots containing query strings. Do not expose plaintext RTMP, callback, HLS or control ports. Do not run the previous static observer or compose stack simultaneously. Verify valid connection, denied invalid grant, heartbeat with progressing media, revocation disconnect, expiry and reconnect. Stop compose and guard, remove generated config and rotate secrets.

This is single-room local source code, not a deployed service. Actual upstream behavior, revocation latency, native timer and media delivery must be rehearsed. Public RTMPS/TLS, network isolation, scalable multi-room worker supervision, media moderation and viewer edge load remain unresolved. No extra infrastructure, migration or APK build initiated.

## TLS-only local variant
Generate guarded config with MOBSTER_LIVE_PUBLISHER_TLS_ENABLED=true and use deploy/selfhost/compose.live-guarded-tls.yaml with MOBSTER_LIVE_TLS_CERT_DIR pointing to an authorized matching certificate/key directory. TLS-only RTMPS on loopback 1936; the observer recognizes rtmpsConn and uses /v3/rtmps/conns/kick. Existing plaintext pilot remains separate. Do not expose publicly or reuse production credentials. No container or streaming rehearsal performed.
