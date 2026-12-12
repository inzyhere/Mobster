# Protected HLS edge — local rehearsal

A separate WSGI media-plane process connects the existing single-room MediaMTX fMP4 pilot to the existing viewer grant API. It is disabled by default and does not change the Render HTTP API, existing feeds or default Compose stack.

GET /hls/{roomUuid}/{resource} requires Authorization: Bearer <viewer grant> on every playlist, init segment and media segment. The room is fixed by operator configuration; only bounded safe basenames are accepted. It asks the fixed HTTPS control origin to authorize purpose=view for each request; no cached allow decision, no token in URL, no redirects, no request header forwarding to MediaMTX. Expiry is checked before and after the media fetch. Private upstream preview credentials remain at the edge. Manifest references are limited to same-directory safe names; unsupported tags, external URLs, traversal, query strings and byte ranges are rejected. Limits: 128 KiB playlist, 10 MiB segment, 5-second socket timeout. Responses are private/no-store. No public CORS or cookie support.

Use only an authorized nonproduction host and migrated test backend with control and grants flags enabled. Keep the existing MediaMTX loopback preview private; its operator credential is not a viewer credential. Set MOBSTER_LIVE_HLS_EDGE_ENABLED=true, MOBSTER_LIVE_ROOM_ID, MOBSTER_LIVE_CONTROL_ORIGIN, MOBSTER_NATIVE_LIVE_EDGE_TOKEN and MOBSTER_LIVE_PREVIEW_PASSWORD using protected environment. From repo root, with existing backend dependencies installed:

```sh
gunicorn --bind 127.0.0.1:8895 --workers 1 --threads 4 --timeout 30 --access-logfile /dev/null 'backend.mobster.live_hls_edge:create_app()'
```

Use an authenticated test viewer to issue a view grant and a player that sends the bearer header for every resource. Start with /hls/ROOM_UUID/index.m3u8. Revoke or rotate and verify subsequent requests fail. Native browser HLS may not support custom headers; future web delivery needs a same-origin secure session or explicit header-capable player. The process is plaintext loopback only; a production deployment needs TLS, network isolation of upstream, concurrency/egress budgets and appropriate actual live media moderation. Do not expose the existing local preview port or use the WSGI proxy on the free API host.

This pilot does not terminate already buffered media or enforce publisher grants on active RTMP connections. Per-request database-backed authorization and the current shared edge quota (240/min per source IP) limit concurrent viewers; scaling requires an explicit authorization/revocation and delivery design. No container launched, stream verified, test run or migration applied.

Publisher admission and active source revalidation now have a separate guarded local pilot; see MOBSTER_LIVE_PUBLISHER_GUARD.md. Neither pilot is ready for public exposure.

Android viewer support now exists for a separately configured HTTPS edge (MOBSTER_LIVE_HLS_ORIGIN) and explicit backend single-room playback opt-in. Local plaintext loopback remains operator-only and cannot be used directly by the app. See MOBSTER_NATIVE_LIVE_API.md. Grant rotation can interrupt outstanding requests; retry reconnects. No public edge or Android build performed.

## Viewer lease renewal
The Android foreground player now renews the exact active viewer grant rather than issuing a replacement every 75 seconds. The authenticated /grants/view/renew endpoint rechecks eligibility and current digest, never revives an expired/revoked/rotated grant, and caps each lease at 120 seconds, room end and 30 minutes from initial issue. At the absolute cap the viewer must explicitly reconnect. No authorization caching, publisher renewal or schema change. Deploy updated backend before updated Android viewer; older backend cannot renew. Tests added, not executed.
