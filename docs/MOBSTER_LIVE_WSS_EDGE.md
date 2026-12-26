# Mobster HTTPS/WSS live media edge (private pilot)

Hostinger inventory has no VPS. The existing Render API serves HTTP only, so a
public RTMPS listener cannot be deployed there. This separate free-plan web
service uses a single HTTPS port: binary WSS from an authorized publisher is
bridged to a fixed, private loopback MediaMTX RTMP listener. Protected HLS is
served under /hls/{room}/{file}, with authorization for each resource. The
original local RTMPS-only pilot is unchanged. The external edge terminates TLS;
never expose the MediaMTX control, RTMP, HLS or callback sockets publicly.

The MediaMTX 1.22.1 HLS reader introduces a cookie-check redirect. The trusted
local CDN secret is the documented server-to-proxy path to a simple HLS session;
the secret is distinct from publisher, viewer and control grants and only talks
to 127.0.0.1. No downstream credentials, redirects, queries or cookies are
forwarded. The public wrapper still checks authorization for every manifest and
segment; it denies access immediately when the publisher tunnel disconnects.
No recording or playback archive (record=false, playback=false, memory-only
bounded HLS window). Media logs disabled to avoid credential leakage.

The private rehearsal mode uses a dedicated room and independent expiring
publisher and viewer grants. It has one connection, max 16 MiB ingest and
64 MiB aggregate egress per process, a maximum 10-minute connection, and two
concurrent HLS requests. No writes or events reach the production database in
rehearsal mode. Public origin routes other than health/authorized media are
closed. It does not enable general camera streaming by itself. The guarded
mode verifies live grant leases with Mobster's backend and runs the trusted
observer; explicit production configuration and real-device validation remain
mandatory. Do not open unlimited traffic: Render's free hours/bandwidth are
shared workspace allowances. Never upgrade a plan or accept overages
implicitly. A process-local byte ceiling is not a workspace billing cap.

The deployed container is assembled from the pinned MediaMTX image and a
minimal Python ASGI server. The optional camera adapter supports the WSS route via a bound, one-client
device loopback relay. Enable only in an isolated debug camera build with the
reviewed encoder artifact, MOBSTER_NATIVE_CAMERA_WSS_ENABLED=true on the
control API, MOBSTER_LIVE_WSS_ORIGIN=wss://mobster-live-media.onrender.com and
MOBSTER_LIVE_HLS_ORIGIN=https://mobster-live-media.onrender.com. The app checks
guarded-pilot readiness before issuing a grant. The direct RTMPS route remains
available by selecting its origin instead. Production release gating remains
unchanged; full Android compile, encoder verification and real-device camera
testing are mandatory before activating real-user streaming.

## Rehearsal

Locally tested pinned MediaMTX v1.22.1, Uvicorn, WebSockets and FFmpeg using
only generated test patterns and silent audio. Actual RTMP handshake and
H264/AAC media traveled through WSS into MediaMTX and the protected HLS
manifest/segments were decoded by ffprobe. Unauthorized publish/view and
post-disconnect playback/replay denied. No copyrighted media or user video
was transmitted.

Configure the isolated service's environment: MOBSTER_LIVE_WSS_MODE=rehearsal,
MOBSTER_LIVE_ROOM_ID (random canonical UUID), MOBSTER_LIVE_CONTROL_ORIGIN
(a fixed HTTPS origin; no requests reach it in rehearsal), distinct random
MOBSTER_LIVE_PREVIEW_PASSWORD, MOBSTER_LIVE_OBSERVER_PASSWORD,
MOBSTER_LIVE_AUTH_CALLBACK_SECRET, MOBSTER_LIVE_HLS_CDN_SECRET,
MOBSTER_NATIVE_LIVE_EDGE_TOKEN, MOBSTER_LIVE_REHEARSAL_PUBLISH_GRANT,
MOBSTER_LIVE_REHEARSAL_VIEW_GRANT (43-character URL-safe grants), and
MOBSTER_LIVE_REHEARSAL_EXPIRES_AT (absolute ISO UTC instant).
Never commit these values. Use the existing environment secret store.

Run tools/rehearse_live_wss.py with MOBSTER_TEST_LIVE_ORIGIN and the room/grant
variables in a private environment. The probe generates a test pattern and
silent audio, tests negative permission cases and verifies HLS with ffprobe.
It closes the tunnel and verifies old view access is denied.

References:
- https://render.com/docs/web-services (public HTTP port)
- https://render.com/docs/websocket (WebSockets)
- https://render.com/docs/free (shared free usage limits)
- https://github.com/bluenviron/mediamtx/blob/v1.22.1/mediamtx.yml (HLS CDN secret/config)
- https://github.com/bluenviron/mediamtx/blob/v1.22.1/internal/servers/hls/http_server.go (trusted proxy/session behavior)
