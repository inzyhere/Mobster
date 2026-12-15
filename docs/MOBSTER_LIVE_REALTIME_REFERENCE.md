# Mobster native Live — product and transport reference

## Owner-supplied visual reference (2026-12-15)

Screen recording: Record_2026-12-15-09-28-22_607c4eab4c0ef209e692c1efee1dd253.mp4 (30.76 seconds).
Observations from sampled frames: immersive vertical live video, compact back
navigation, chronological chat over the video with avatar and username,
translucent bottom gradient, compact inline composer, floating hearts,
keyboard-aware chat input, and transition to another live broadcast. The
reference also shows gift affordances and a momentary dark loading screen.
Use the interaction pattern, not the reference's branding or personal media.
Do not publish the recording or viewer identities in this repository.

## Product contract

Create (+) replaces Live in the bottom navigation as planned. Go Live belongs
in Create alongside the other native creation modes. Viewers discover ongoing
broadcasts through recommendations, relevant discovery/search and creator
profiles; tapping a vertical live item opens the immersive live viewer.
Retain persistent playback and consistent Mobster light/dark palette. The
video stays visible when chatting, and composer/keyboard must not overlap
controls. Swipe between live rooms using bounded adjacent-room preparation
and release departed-room resources. Avoid a permanent black loading state.
Support likes/hearts, real-time messages, creator identity, live status,
viewer count and owner/moderator controls. Gift UI is a visual reference,
not authorization to implement payments, gifts or virtual currency.

## Real-time architecture

Separate audiovisual transport from application events. WebSockets (WSS)
carry room state, chat, reactions, presence/viewer estimates, moderation,
pinned messages, stream health and supported control events; never use
general-purpose WebSockets to relay the main encoded video to all viewers.
Existing native_live_control, native_live_grants and native_live_chat modules
remain authorization and lifecycle foundations. Existing chat snapshot
pollAfterSeconds=5 is a degraded fallback, not the normal realtime design.

Candidate architecture: use a room-scoped event gateway with authenticated
short-lived connection tickets, server-controlled membership and per-room
monotonic event sequence, client deduplication, reconnect cursor replay and
snapshot resync after a gap. Durable chat/mutations and moderation continue
through authoritative database transactions and existing checks; broadcast
only committed approved state. Never trust client viewer counts or roles.
Coalesce ephemeral reactions/presence, expire disconnected viewers, bound
queues and event sizes, rate-limit abusive sends, recheck blocked/revoked
accounts, disconnect after withdrawal, and reconnect silently using existing
valid authentication. No forced user re-login or arbitrary login/session cap.
Avoid using a shared in-memory process as the sole cross-instance event bus.

Use WebRTC/WHIP for native camera ingest and interactive low-latency media
where supported by the actual Pulse infrastructure; viewer WebRTC egress
where available and authorized. Retain low-latency HLS or existing HLS
fallback for audience scale/device compatibility. Standardized WHIP:
https://www.rfc-editor.org/rfc/rfc9725.html
Cloudflare Durable Objects with WebSocket Hibernation is a candidate for
room coordination, subject to actual available quota and authorization:
https://developers.cloudflare.com/durable-objects/best-practices/websockets/
https://developers.cloudflare.com/durable-objects/platform/pricing/
WebTransport/HTTP3 is an optional future transport for event workloads only
after Android/web support, measurable benefit and infrastructure validation:
https://developer.mozilla.org/en-US/docs/Web/API/WebTransport_API
These are candidate transports, not verified capabilities of current hosting.
Use Pulse only for live media per project policy. No new paid infrastructure,
billing activation or provider bypass. A WSGI HTTP app alone is not a
WebSocket server; an appropriate realtime gateway/runtime is required.

## Verification and next work

1. Build shared Create entry and native immersive live viewer from reference.
2. Audit existing Pulse ingest/edge grants and actual deployed infrastructure.
3. Implement room event contract and durable event/replay path; integrate WSS
   and keep snapshot fallback. No mock counts or fake realtime UI.
4. Wire creator start/end, viewer join/leave, approved chat, reactions and
   moderation; implement lifecycle recovery and account isolation.
5. Integrate supported low-latency media transport, preserve HLS fallback.
6. Measure camera-to-viewer latency, event latency, reconnection, missed event
   replay, moderation, rapid room switching, keyboard behavior and bandwidth
   on actual Android devices. Confirm production cost/quotas before enabling.

This document records the reference and implementation requirements only.
No realtime service or live deployment is enabled by this change.
