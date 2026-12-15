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
