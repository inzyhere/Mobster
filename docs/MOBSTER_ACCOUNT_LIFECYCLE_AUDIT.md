# Account lifecycle and suspension readiness

This is an implementation audit of Mobster's own source, not a production
security certification. Account status can be active, suspended or deleted
(migration 001). There is no production operator suspension or deletion route
in this change. Updating one database field would not constitute a complete
fair account restriction.

## Enforcement inventory

| Surface | Current source evidence | Required before account suspension |
| --- | --- | --- |
| Native password / passkey, refresh and bearer | `auth_service.py`: active-account lookup, account lock, assurance and expiry; `passkey_service.py` active-account checks | Invalidate existing refresh/access sessions and outstanding factor/recovery continuations atomically; ensure all dependent sessions and grants stop or expire |
| Account-bound feed credentials | `feed_repository.py` previously validated just token digest, expiry and revocation; source change now requires active account on issuance and resolution, anonymous flow unchanged | Revoke bound feed tokens during lifecycle transition so a later restoration does not revive pre-restriction tokens |
| Realtime | `realtime_gateway.py::authorized_replay` rechecks live native bearer, active account and factor assurance; scoped stream authorization separate | Verify every websocket reconnect and already-open stream path, publisher/recipient eligibility, queue cleanup and race behavior |
| Social and profile visibility | `feed_repository.py` ranked candidates, `profile_media.py`, `relationship_service.py`, `comment_service.py` include active-account checks; migration 108 relationship visibility function | Regression matrix for every profile/search/feed/cache/detail/comments/carousel surface, including previously authorized pages and logout/account replacement |
| Native media | `media_delivery.py`, `creator_catalogue_delivery.py` check active account when admitting access. The latter can issue object-store presigned URLs with TTL up to 300 seconds | Identify independent provider URLs, grant revocation behavior and currently streaming ranges; cannot promise recall of bytes/downloads already delivered or previously issued bearer URLs |
| Stories, live rooms and DM | `story_service.py`, `native_live_control.py`, `native_live_grants.py`, `dm_relay.py` have account/relationship checks | Explicitly close active publishing capabilities, reject worker replay of queued writes, recheck recipient visibility, expire ephemeral media without storing streams or reading DM plaintext |
| Async uploads/publication | `creator_assets.py`, `creator_cloud_store.py`, `publication_notifications.py`, upload worker/finalization routes have independent state machines | Fence pending jobs against the same account restriction revision; retries must not publish content after a restriction; test queued and in-flight cases |
| Push | `push_devices.py`, `push_outbox.py`, `moderation_push.py` bind current sessions and account status; revoked sessions remove push-device bindings | Generic notice cannot disclose protected details and may race with provider acceptance. Distinguish provider acceptance from delivery. A disabled account may not receive normal authenticated push |
| Notice and appeal | `consumer_moderation.py` currently requires an active native bearer and a matching recipient. `auth_service.py::authenticate_access_token` denies suspended accounts. Recovery paths are also active-account scoped | **Blocking gap:** provide a separately scoped, owner-verified limited appeal/recovery session before offering full suspension. It must not authorize publishing, private content access, messaging or other regular account APIs |
| Android cached/offline state | Existing owner- and generation-scoped caches and live authorization guards preserve user boundaries | Verify logout and restriction invalidation, bounded cache expiry, no claim that user's already saved files can be remotely erased |

## Decision

The operator Accounts lane can already read coarse security state and explicitly
revoke existing consumer sessions. That differs from suspending account access.
A full lifecycle feature needs a bounded, reversible, policy-coded restriction,
an expiry/review process, independently audited fresh proof, appropriate notices
and a restricted appeal/recovery path. Do not expose generic account-status SQL,
credential resets, private data, or an irreversible delete button. Account
closure should have an owner-verified deletion/retention workflow rather than
an unreviewed operator mutation.

The immediate safe code change fences account-bound feed token issuance and
resolution with the active-account predicate. It introduces no paid resource,
new cache or background job. A disposable PostgreSQL test covers existing and
new token denial for a synthetic suspended account and unchanged anonymous
access. This alone does not establish full suspension enforcement. Future
activation requires the remaining surface/race tests and the limited appeal
path, not merely migration or UI presence.

### Publication transition fence (migration 145)

All ordinary catalogue and social publication insert/transition paths now
require an active creator inside the database transaction, including a late
queued writer using an earlier authentication decision. The trigger takes a
shared lock on the account row, conflicting with an account status update.
A future account lifecycle implementation must handle lock ordering and
deadlock retry safely when it also modifies content rows. The trigger does
not require publication workers to gain account-table write permissions.
The function has a fixed trusted schema search path and no public EXECUTE;
an isolated test exercises a temporary shadow table, inactive direct insert,
draft-to-published transition, social post insert, active publication and
moderation/withdrawal after restriction.

It does not cancel jobs, remotely recall already-delivered bytes, forbid
draft staging, or cover comments, live/DM, private grants, visibility-only
changes or already-open sessions. Do not infer that full suspension can be
activated. Existing published rows are not changed by applying this migration.
