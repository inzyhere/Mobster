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


## Owner amendment — Community, Pulse and living the live moment

The owner explicitly directs that the original Pulse/Pulses product concept
and the idea of "living the live moment with audience" be brought back in
full, combined with the Live feed in a single Community surface. Pulse and
Live must share the realtime event-delivery foundation, not become unrelated
feeds or separate polling stacks. Community is a shared live-moment experience,
not merely a static social post list. The existing Pulse implementation and
historical product specifications must be audited before implementation;
the exact original Pulse feature contract has not yet been recovered, so do
not silently replace it with a newly invented definition or conflate the
product feature with the Pulse live-media transport.

Navigation: remove the earth/globe icon from the Home screen and place the
Community entry in that exact slot. Remove the obsolete globe entry, rather
than adding a duplicate navigation item. Create (+) still replaces Live in
bottom navigation; Go Live remains inside Create. The Community destination
hosts the unified Pulse/Live feed, with the immersive viewing reference
above for actual live broadcasts. Audit the Me screen and remove redundant
UI, descriptions and duplicate actions; preserve necessary account, security,
profile and functional controls. Do not delete unrelated backend features
merely because a navigation affordance is removed.

Realtime delivery: share authenticated room/moment event contracts, ordered
events, reconnect/replay, presence, audience reactions, chat, moderation,
and supported state updates across Pulse and Live. Only real authoritative
events and audience information may appear. Reuse the existing ranking/feed
foundation where appropriate, with cursor pagination and bounded prefetch.
Use WSS as primary event delivery, with validated advanced transport only
where supported; Pulse live-media transport policy remains unchanged.
No forced re-login, new paid service, or fake realtime state.

Execution order overrides any earlier roadmap ordering: complete the already
pending development work (including Create/publishing integration and
outstanding media work) first. Only then implement the unified Community
feed, restore the original Pulse experience, connect Live with shared realtime
delivery, replace the globe affordance and simplify Me. Verify and test the
complete changes; keep the canonical branch as the source of truth.
This is a deferred product requirement, not an instruction to start that
implementation or activate infrastructure now.


## Recovered original Pulse contract

The authoritative original product specification is [MOBSTER_PULSE_SPEC.md](MOBSTER_PULSE_SPEC.md).
Pulse is a short-lived shared audience moment: express, notice, join, add a
different expressive twist, evolve and fade. It is not a generic emoji rail,
like counter, chat replacement, or ranking input. Preserve the privacy floor
of five participants for public counts and sentiment, private participation,
withdrawal, reduced motion, and server-verified live eligibility. In
particular, the reference recording's floating hearts must not become a
second competing live expression system.

Community now replaces the Home globe shortcut and opens the existing
live discovery feed, with a native room preview section and existing
paginated room browser. Provider live cards retain canonical Pulse identity
and the existing overlay. Go Live stays inside Create; the temporary Watch
live bridge is removed. This is UI/feed integration, not a new unified
backend ranker or a replacement for the Firebase Pulse service.

The original Pulse code still uses Firebase authentication, Functions and
Firestore listeners. It needs a native-auth, privacy-preserving migration
and a server-authoritative native room adapter. Do not expose raw
participation or bypass provider verification. The final shared realtime
event gateway must carry both live and Pulse state; no second independent
event infrastructure should be introduced. Android compilation, room
playback and production verification remain pending.


## Native immersive viewer increment

Native room selections from Community and the existing room browser open a
full-width vertical pager. Adjacent eligible live rooms are discovered
through existing account-bound feed continuations; only metadata is prepared.
The settled page alone mounts the protected foreground player, room chat
and Pulse state. The existing authorization, grant renewal, and playback
error paths remain in force; no grant or extra player is pre-created for
another room. AndroidView video surfaces let the Compose pager handle vertical
gestures, while explicit Previous/Next actions remain accessible.

Video remains the main canvas, with compact creator/title and controls,
a translucent bottom chat area, keyboard-aware layout, and a compact Pulse
overlay above chat. Pulse is the existing shared-moment experience, not a
second generic reaction rail. Report/remove, moderated message visibility,
and idempotent chat writes use the existing backend. The compact mode permits
cycling through available moments rather than suppressing less popular
expressions. Small/keyboard-constrained layouts prioritize the chat composer.
Actual screen insets, swipe behavior, accessibility and visual fidelity
require Android device testing.

This increment covers native protected live playback; external providers
still use the existing authorized player path. Viewer presence counts,
pinned messages, realtime subscriptions/replay and live delivery without
polling remain part of the final common realtime gateway. No synthetic
counts, gift payments, additional hosting or protocol activation. Tests for
room-list eligibility and stable ordering were added but not run in Gradle.


## Unified Community discovery feed

The Community entry now renders native current-live room metadata and the
existing external live-discovery results in a single vertical feed. Each
source keeps its existing ranking and pagination, with independent
failure/retry state for native rooms. The merger interleaves newly available
lanes without rearranging the already displayed prefix. Expired native
schedules are removed and stale native observations route to the room browser
rather than claiming verified current playback. External discovery remains
provider metadata, not proof of live eligibility for Pulse. The server-side
verification gate is unchanged. Scheduled rooms and unverified source-page
discovery remain accessible through the Rooms and Sources actions rather
than being mixed into the current-live list.

Native cards open the protected immersive viewer; external cards explicitly
open their existing authorized player with canonical Pulse identity when
available. External providers are not yet part of the native vertical pager.
Live discovery bypasses persisted feed restoration and staging of older
candidates, and a refresh discards old live observations. Pulse activity
never enters ranking. No new cross-provider ranking model, presence count,
or realtime transport is claimed. Device behavior, source availability and
consolidated compilation/tests remain pending.


## Mixed Community swipe viewer and Me cleanup

Community now opens a shared vertical viewer with native and external live
entries in feed order. The viewer takes a bounded snapshot of already-loaded
metadata (at most 40 entries, up to ten before the selection). Only the settled
entry mounts playback. Native entries retain protected room grants, chat and
Pulse. External entries reuse the shared authorized resolver/player, with
foreground-only ownership and canonical Pulse identity where supported;
the native chat API is not used for external broadcasts. No provider bypass
or speculative playback grant. Realtime presence and reactions remain for
the final event gateway. Extending the mixed pager beyond its loaded window,
device gesture/ownership testing and provider playback verification remain
pending.

The native Me root now groups library and creator actions, with less-used
account tools collapsed. Existing privacy, moderation, library and publishing
routes are retained; redundant guest sign-in text and duplicate Community
label removed. No backend, schema or deployment changes.

## Foreground lifecycle and replay continuity checkpoint

The shared Android realtime client now retains its in-process replay cursor and dirty revisions across a temporary loss of all foreground leases for the same signed-in account. It disconnects the socket and discards scoped snapshots while there are no active leases. An account change or sign-out clears replay state immediately; no persistent cursor or new socket is introduced. Live chat and Pulse defer their existing HTTP fallback by 1.5 seconds to give the shared socket a chance to provide the initial scoped snapshot; a late fallback response must not replace a received socket snapshot. Pulse's expiry clock does not tick when its moment list is empty.

Protected foreground media uses an identity-scoped service lease: disposed binding callbacks are ignored, only the current lease renders the shared player, and an older lease cannot stop or clear a newer lease on disposal. Regular playback replacement and service destruction invalidate the restricted lease. The existing Community discovery and standalone room lookahead cancel on coverage/lifecycle changes instead of continuing room requests behind a viewer. This does not change native HLS grants, provider transport, Pulse participation, backend routes, or the existing mixed-feed product design.

Verification: isolated Kotlin checks against source matching Git blob 8f08b86c7d0044f0fcc316e6f8343c8b57ff6283 passed four scenarios (10,000 same-account replay transitions, account/sign-out isolation, mailbox overflow, and deadline/idle resume). A JUnit replay regression case was added. Full Android compilation, simultaneous surface handoffs, actual foreground/background reconnect, Live grant renewal and device measurements remain unverified. No APK, production deployment, or CI dispatch.
