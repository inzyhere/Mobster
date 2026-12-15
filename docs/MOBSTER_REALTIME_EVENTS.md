# Mobster shared realtime event delivery

## Phase 1 — committed account event journal (migration 076)

A realtime event is an invalidation, not a second source of truth. The
existing authenticated REST APIs own authorization, state, moderation and
privacy. Account events contain only a sequence and a topic. They never
contain a user ID other than the internal account routing key, message text,
emotion, content ID, storage URL, credential, grant or notification payload.
The notification inbox still enforces current visibility and block rules.
Do not generate a push notification solely from an invalidation signal.

The account journal uses a transactional per-account sequence, not a global
sequence allocated before commit. Writers acquire the same account-head row
lock, so replay cannot skip a slower uncommitted event. The journal and
business mutation commit or roll back together. A PostgreSQL NOTIFY on
mobster_realtime_account is a private post-commit wakeup hint, not durable
delivery. Never relay its database payload to arbitrary clients.

Migration 076 attaches triggers to existing notification creation/read/dismiss
and owner content publication/visibility/moderation/rights/safety/availability
changes, including worker-side updates. Initial HTTP library/profile/block
mutation producers are gated by MOBSTER_REALTIME_ENABLED. Database triggers
start recording when the migration is applied even if the serving flag is off;
apply in rehearsal first and benchmark transaction contention, especially
mutations that touch multiple owners. No historical backfill. Keep the latest
256 events per account; account deletion cascades the journal.

GET /v1/me/events?after=123&limit=64 derives the account solely from the
authenticated bearer, never from a request account ID. The read route is
disabled by default (MOBSTER_REALTIME_ENABLED=false). It validates the active
account, bounds replay to 64 events, serializes sequence numbers as decimal
strings, and returns version, cursor, reset, topics, events and hasMore.
A missing cursor, retention gap or cursor ahead of the server returns reset
with the allowed topics; clients must fetch authorized snapshots and only
then commit that cursor. An ordinary response never skips remaining events.
Apply a batch idempotently and persist the cursor only after processing.
HTTP replay is a recovery primitive, not the intended foreground transport.

## Remaining transport and producer integration

- Add a bounded WSS gateway on an appropriate WebSocket-capable runtime.
  Existing Render Gunicorn WSGI cannot handle this by itself. Use a shared
  database wakeup listener (direct non-pooled PostgreSQL connection required)
  or an approved event bus, and coalesce wakeups. Reconnect/replay protects
  against lost notifications and restarts. No per-socket database connection.
  Revalidate authentication and account state, restrict origins, rate-limit,
  and close slow consumers; no forced account re-login.
- Extend the common event contract to authorized content/room subscriptions,
  approved chat, presence, and privacy-protected aggregate Pulse. Never publish
  raw per-participant Pulse mutations, private chat or unfiltered counts.
  Prevent leaking hidden/pending interactions through event timing where
  relevant. Use scope-specific authorization and bounded coalescing.
- Cover all remaining producers: comments/replies, like/unlike, follow/unfollow,
  feed publication to eligible audiences, upload processing/status, moderation,
  music/library and settings changes. Account-owner content invalidations are
  not follower fan-out, and notification producers cover only existing inbox
  kinds. Avoid synchronous high-fan-out writes and cross-account lock cycles.
- Integrate Android lifecycle-aware WebSocket connection, cursor replay,
  account isolation, snapshot refresh, unread counts and background push
  delivery with existing notifications/preferences. No fake counters or
  push for every transient event. Remove primary polling only after WSS
  reliability is verified; retain bounded recovery fallback.
- Test transaction rollback, concurrent commits, replay gaps, block/revocation,
  privacy, account switch, slow clients, reconnect storms, quota and actual
  free-tier capacity. No production activation, paid services, or deployment
  without explicit authorization.

This phase is the journal and authenticated replay foundation only, not
a working WebSocket gateway or completed app-wide notifications.


## Phase 2 — optional authenticated ASGI WebSocket gateway

The gateway is implemented in backend/mobster/realtime_gateway.py, with an
optional ASGI entrypoint at backend/asgi.py. The current Render blueprint and
Gunicorn WSGI entrypoint are deliberately unchanged. No new hosting service
is required by this design. A rehearsal may install the separate runtime
requirements and run from backend/:

    pip install -r requirements-realtime.txt
    uvicorn asgi:app --host 0.0.0.0 --port "$PORT" --workers 1 --ws websockets --ws-max-size 1024 --ws-max-queue 4 --ws-ping-interval 25 --ws-ping-timeout 20 --ws-per-message-deflate false --no-access-log

Use a TLS-terminating trusted proxy for public WSS. Rehearsal needs migration
076, MOBSTER_REALTIME_ENABLED=true, normal DATABASE_URL, and
MOBSTER_REALTIME_LISTEN_DSN pointing to a direct, TLS-required PostgreSQL
connection to the same database, not a transaction-pooler endpoint. Never
put database credentials in client configuration. Without the feature flag
or an available listener, new socket admission fails closed. Existing HTTP
routes remain available via the WSGI bridge; streaming, large uploads,
request limits and security middleware need parity tests before switching
the deployed runtime. The direct listener may prevent Neon compute from
autosuspending; verify actual free-tier compute usage before enabling.

Protocol v1:
- Connect to WSS /v1/realtime with the native Authorization: Bearer header.
  No account selector, query-string token, cookies or arbitrary room names.
  Origin headers, if present, must match configured exact origins
  (MOBSTER_REALTIME_ALLOWED_ORIGINS). Android can connect without Origin.
  Browser clients will require a separate short-lived ticket flow because
  browser WebSocket APIs cannot set this header.
- Client sends {"type":"resume","cursor":null} on initial connection, or the
  decimal-string cursor of its last successfully processed batch.
- Server sends {"type":"events", ...existing replay response fields}.
  Client refreshes authorized snapshots or marks affected caches dirty
  durably, then sends {"type":"ack","cursor":"<received cursor>"}.
  A reset requires invalidation of all listed topics before acknowledging.
- At most one outstanding batch. The server requires matching acknowledgment
  within 30 seconds. A slow consumer or transient failure reconnects from
  its last applied cursor with client-side exponential jittered backoff.
  The transport is at-least-once; duplicate invalidations are harmless.
- Native credential expiry/revocation is checked before each replay and
  periodically during idle repair (45–60 seconds, plus DB queue latency).
  After upgrade, 4401 indicates expired/revoked credentials, 4400 invalid
  protocol, 1013 temporary capacity/unavailability. Before upgrade,
  server/proxy may expose the rejection as HTTP 403 instead. A client
  must refresh its native token silently through the existing session flow,
  never request an unnecessary login.
- A single direct PostgreSQL LISTEN connection per process dispatches
  private account wakeups; the journal remains authoritative. Wakeups are
  coalesced; listener reconnection wakes all local subscribers. Periodic
  repair catches a missed NOTIFY. No per-socket listener/database connection.
  A four-thread bounded database executor and 128 concurrent transport slots
  per process plus burst/refill admission shaping protect this initial
  runtime. These are process resource bounds, not account/session lifetime
  limits. Distributed admission, fairness, latency and load need rehearsal.

Current scope is account invalidation delivery only. Room subscriptions,
public content fan-out, remaining producers, Android connection/reconnect
implementation, notification UI and background push remain pending.
No deployed WSS endpoint or real PostgreSQL integration test is claimed.


## Phase 3 — additional committed feature producers (077)

Migration 077 adds opt-in transactional staging for real changes to feedback,
follows/unfollows, comment submissions and moderation transitions, comment
likes, platform upload lifecycle, creator-cloud publication outcome and avatar.
Existing 076 notification/content triggers and library/profile/block API
producers are unchanged. A duplicate request that changes no watched row
does not enqueue a new trigger event. The private actor receives library
invalidation; public like changes also invalidate eligible creator content.
Dislikes/not-interested do not generate a creator notification. Pending comments
are author-only; approved visibility transitions invalidate eligible creator
and parent-author comment views, with block checks. Reply invalidations are
not new persistent inbox entries. The inbox now rechecks an active follow.
Existing notification deduplication and moderation gates remain authoritative.

New staging is disabled by default. Rehearse migration 077 and run the ASGI
gateway against the same rehearsal database, then explicitly enable staging:
UPDATE mobster_realtime_producer_config SET enabled=true WHERE singleton;
Disable staging before intentionally stopping the relay for an extended time.
Committed pending rows are drained even when new staging is disabled.
Monitor queue count/oldest age, database storage and relay lag; the pending
queue is not size-capped, so sustained outage must be handled operationally.
No production flag or database has been changed.

The same direct PostgreSQL listener receives pending wakeups. A separate
bounded task drains up to 256 rows per transaction, coalesces account/topic
pairs within the claimed batch, appends journal entries and deletes exactly
the claimed rows in the same transaction. Failed transactions retain their
rows. Transaction advisory locking coordinates replicas, and 30-second
repair wakes recover missed hints. Capture in the original transaction and
journal materialization are separate commits; the outbox is durable between
them. Existing direct producers remain separate; cross-transaction ordering
is journal order, not global business-event chronology. Run concurrent
Postgres rehearsal, lock/deadlock and retention tests before activation.

Still required: authorized viewer/content subscriptions (including
external discussions), follower feed publication fan-out, persistent reply
and additional notification types, remaining settings/music/processing
signals, live chat/Pulse realtime, Android consumers and background push.
The new producers are private invalidations, not a complete realtime
public feed or notification delivery system. Unit tests added, not executed.


## Phase 4 — authorized view subscriptions (078)

The existing /v1/realtime connection now accepts an optional scopes array on
the resume frame. Old account-only clients remain compatible. A connection
may subscribe to one discussion (optionally one parentId for replies), one
native chat or Pulse scope, or chat and Pulse together for the same native
room. Example resume:

    {"type":"resume","cursor":"42","scopes":[{"kind":"discussion","id":"<canonical UUID>"}]}

Scope selection is immutable for this connection in v1; reconnect with the
last acknowledged account cursor on a view change. There is no separate
transport service. MOBSTER_REALTIME_SCOPES_ENABLED defaults to false.
Migration 078 adds public approved-comment, comment-like, public-like,
approved-chat and room-state wakeups gated by the existing producer config.
Raw routing hints never go to clients. Each scope read rechecks the native
token and uses existing discussion, native room and block visibility
checks. Pending comments/chat are visible only to their author, as in REST.
Dislikes remain private. A viewer's public like count excludes blocked and
inactive accounts. A missing/denied/ended scope returns available:false.

The server sends a scope frame with scope, revision (SHA-256 of the
authorized snapshot), available and data if available. Client acknowledges
after applying the snapshot:

    {"type":"ack_scope","scope":{"kind":"discussion","id":"<canonical UUID>"},"revision":"<received revision>"}

Scope snapshots are replacements for the currently subscribed first page
(20 comments or selected reply page, 50 chat messages, bounded Pulse
moments), not a durable message event stream or full pagination. Account
journal replay and scope snapshots share one outstanding acknowledgement
at a time. A new connection always sends an initial snapshot, even if the
client has an account cursor. Unchanged snapshots are suppressed.
Public wakeups coalesce to at most one read per second per scope; repair
reads run every 20s for discussion, 10s for chat, and 5s for Pulse. Pending
author-only changes can wait until repair. No Pulse mutation NOTIFY is
created; fixed-cadence authorized snapshots protect against directly
broadcasting individual participation timing. Below the privacy floor,
nonparticipants do not receive the precise expiry timestamp in WSS; the
client must remove moments on replacement snapshots and not infer a
count from expiry. This does not solve all aggregate differencing or
timing side channels, including the existing REST contract. Privacy
and capacity rehearsal remain mandatory. The snapshot path is
viewer-specific and has not been optimized for mass audience fan-out.

External registered discussions use the existing discussion authorization;
external live Pulse is not yet subscribed through WSS because it requires
provider verification, not just a room UUID. Presence, follower feed
fan-out, notification types, Android subscriber, background push and
continuous viewer pagination remain pending. All flags/deployment remain
unchanged. No database or live-network tests executed.


## Phase 5 — external Pulse scopes and native connected audience (079)

The same WSS resume frame now accepts one external live Pulse scope:
    {"kind":"external_pulse","id":"live_<canonical hash>","provider":"youtube","providerStreamId":"<video ID>"}

The server canonicalizes and validates the provider identity using the
existing external Pulse identity function, authenticates before provider
I/O, then rechecks the native session before reading the authorized
snapshot. The existing public-live verification, shared cache, official
YouTube API credentials, PeerTube host allowlist, and committed daily
provider budget are unchanged. Unverified, ended, upcoming and unavailable
streams yield available:false. The same five-second privacy-filtered
snapshot cadence and ACK protocol apply; no raw participation signals.
A dedicated two-thread executor prevents slow provider checks from using
all account delivery threads. External provider quota, DNS/network failure
and verification contention can still temporarily make Pulse unavailable.
No unlimited external API access is claimed.

Migration 079 adds short-lived native room presence, separately gated by
MOBSTER_REALTIME_PRESENCE_ENABLED=false by default. An authorized chat or
Pulse scope refreshes an account/room lease for 35 seconds, with conditional
renewal to avoid writing on every snapshot. Multiple devices for the same
account do not increase the count. Room access, current account state and
block relationships are rechecked. Snapshot presence is a coarse band of
connected Mobster accounts, suppressed below five, not a provider-wide
viewer count or proof that video is playing. No identities or session IDs
are included. Disconnects expire naturally; no login/session limits.
The existing shared gateway relay runs bounded expired-row cleanup
approximately once per minute while the presence flag is enabled.
Disable only after stopping new leases and cleaning expired records, or
schedule separate cleanup. Do not use these records for ranking,
notifications or long-term audience history.

Provider verification and per-viewer reads still need capacity and privacy
testing. No public external presence counts are synthesized. Remaining
work includes Android WSS consumer, notification expansion and fan-out,
background delivery, full runtime/migration tests and actual deployment.
Unit coverage was added, not run. No production flags or credentials changed.


## Phase 6 — shared Android consumer

One process-local OkHttp WebSocket client uses the existing native session
store, HTTPS API origin, serialized silent token rotation and lifecycle
leases. Main app, native chat, native/external Pulse and notification inbox
share the connection. Active view changes reconnect with the last applied
account cursor; paired native chat/Pulse scopes share one socket. Other
activities only connect when a realtime lease is mounted. Account changes
cancel the previous generation and clear all previous-account state.
No token is stored outside the existing encrypted session store or logged.
Explicit 4401 may silently rotate a rejected token; an ambiguous handshake
403 does not trigger forced token rotation. Transport pings, jittered
exponential backoff and bounded callback buffering handle disconnection.

Account batches validate decimal sequences, allowed topics and continuity.
ACK follows publishing in-memory dirty generations; cursor is intentionally
not persisted across process restart or last-lease release, so the next
connection resets instead of incorrectly claiming durable application.
Scope ACK follows publication of the validated, account-bound snapshot
into shared state. This is not a persistent message inbox. Existing REST
APIs remain authoritative for all writes and fallback. Pulse and chat
consume scoped replacement snapshots, stop routine REST refresh once a
snapshot is received, and resume existing fallback on disconnect.
Hidden Pulse expiry is nullable and replacement snapshots remove expired
hidden moments. Notification inbox refreshes from the existing authenticated
endpoint when its dirty generation changes.

Remaining: discussion and feed card subscriptions, all other account topic
consumers, notification badge and persistent additional notification types,
fan-out, background push, presence UI, runtime/device and migration tests.
No Android build or production WSS activation performed. The current
disabled gateway may reject connection attempts; clients back off and
retain REST functionality. Unit cursor tests added, not executed.


## Phase 7 — Android view synchronization and unread badge

The active native comment screen subscribes to a discussion, or the opened
reply thread, on the shared connection. Authorized snapshots replace the
corresponding first page (including comment reactions and reply counts).
They do not overwrite an in-flight local mutation. Subsequent pages are
loaded through the existing REST cursor. An unavailable snapshot clears
the visible discussion; no unfiltered public counter is exposed. The
existing REST loading and manual retry remain. The server's top-level
likeCount is not yet wired to every feed-card reaction UI.

Account topic generations now refresh native Home content, Community posts,
Me profile/avatar, library, followers/following/blocked lists and upload
status when their relevant destinations are active. Refreshes are coalesced
and deferred around existing operations. Existing upload auto-publication
repair remains; no new high-frequency upload polling. Owner invalidation
is not follower feed fan-out. Not every external or legacy surface is
covered.

The existing authenticated notification endpoint accepts summary=1 and
returns unreadCount capped at 100, using exactly the inbox's current
visibility predicate. Home/Community display 99+ above 99; no badge is
shown when unknown or zero. The inbox refreshes on relevant account
invalidations and retains its authorized REST mutation path. Live chat
displays only the server-supplied coarse connected Mobster account band,
never a fabricated or provider-total viewer count.

Remaining: public feed fan-out, further notification kinds/preferences,
all card reaction UI, background push, durable cross-process consumer
state, full paging behavior, and consolidated Android, Postgres and
network tests. Added unread-summary unit coverage, not executed. No
migration or production activation in this phase.


## Phase 8 — follower feed invalidations and reply notices (080)

Migration 080 adds a coalesced per-content follower queue. Public content
publication and visibility lifecycle changes enqueue one bounded job rather
than synchronously writing to every follower. The shared gateway relay
claims one job at a time, rechecks current publication, moderation, rights,
availability, creator and attachment eligibility, then selects up to 100
active current followers with bidirectional block checks. It stages only
generic content invalidations in the existing durable relay; cursor
advancement and staged records commit together. The queue keyset advances
in UUID order and a new content transition resets the job. A job that is
no longer eligible is discarded, not broadcast. This is new-publication
invalidation, not guaranteed removal delivery, a historical backfill or
forced insertion into every personalized feed. The existing feed ranker,
visibility checks and local suppression remain authoritative. No push or
persistent inbox item is generated for each new publication.

The existing social-post notification inbox gains comment_reply, grouped
by recipient, actor and post. An approved reply can notify an eligible
parent author, but not the actor or the post creator already covered by
the existing post-comment producer. Pending replies produce no notice.
The inbox and unread summary recheck the currently approved parent and
reply, post and attachment visibility, active accounts and blocks.
Removal signals invalidate the parent author's inbox. Android displays
the new kind in the existing notification screen. This increment uses the
existing social-post foreign key; external discussions and standalone
catalogue comment replies still need their own notification references.
Reply grouping intentionally avoids repeated actor/post spam.

Follower staging uses the existing disabled-by-default producer config.
Reply notification triggers begin on migration application independently
of that config, like the existing inbox. Rehearse migration before
production; monitor backlog, lock contention and delivery delay.
Tests added but not executed. Remaining: full feed-card reaction
synchronization, more notification kinds/preferences, background push,
and consolidated verification. No production changes in this increment.


## Phase 9 — native feed-card reaction synchronization

A reactions scope takes a canonical sorted list of up to twelve native
content UUIDs on the existing authenticated socket. Android combines
composed card leases into one scope, prioritizing an open discussion or
live view over feed cards. Scope registration uses existing discussion
wakeups for likes and approved comments; private account invalidations
also mark the batch dirty. The existing coalesced one-second wakeup and
twenty-second repair cadence remain in force. No new socket per card.

One bounded viewer-authorized snapshot contains each eligible native
card's like state, dislike state, viewer-filtered public like count and
approved top-level comment count. Other viewers' private reactions are
not disclosed. Missing rows in a valid snapshot remove ineligible cards
from the current list. A local mutation keeps its confirmed response;
an incoming snapshot is not applied during that card's active write.
Android preserves the existing authorized REST mutation paths.

This covers the shared NativePostCard across its consumers. External
provider metrics and legacy/player-specific reaction controls are not
replaced by native counts. Subscription changes still reconnect, so
fast scrolling, local-write races, stale snapshots and high-volume
aggregate query cost need device and database rehearsal. No migration
or production activation here. Unit tests added, not executed.
Notification preferences, further persistent kinds and background push
remain separate next increments.


## Phase 10 — notification preferences (081)

Authenticated GET/POST /v1/me/notifications/preferences returns or patches
account-owned boolean preferences. Likes, comments, replies and followers
default to enabled, preserving the existing inbox. Disabling a category
hides it from both the inbox and unread summary; underlying deduplicated
records remain, so re-enabling a category restores still-eligible activity.
Account preference changes generate a private notifications invalidation
through the existing journal. Partial writes preserve untouched fields
across devices. Android exposes the four category switches from the inbox
settings icon; there is no extra authentication flow. A server-side
pushEnabled field defaults to false, reserved for explicit opt-in when
background delivery is implemented. It is not yet exposed in Android
and does not send anything.

This migration is required before deploying the new inbox SQL. Existing
feed delivery and Pulse remain independent of these controls. Additional
inbox kinds require explicit preference mapping before being surfaced;
unknown kinds fail closed. No push provider, device registration or
production activation was added. Unit tests added, not executed;
migration, Android compilation and cross-device testing remain pending.
