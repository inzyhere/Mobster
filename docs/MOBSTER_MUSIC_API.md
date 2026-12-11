# Mobster Music API v1

Shared platform-neutral HTTPS API for Android, future web and iOS.

- GET /v1/feed?surface=music&limit=30&cursor=... — published, public, rights-cleared audio catalogue only; optional native bearer; X-Feed-Session binds interests to guest or account session. Returns items, nextCursor, feedSessionToken. Signed keyset cursor covers chronological candidate pages ranked within each page.
- GET /v1/feed/music/{contentId}/playback — X-Feed-Session required, optional matching bearer. Previously served audio only; existing delivery adapter rechecks eligibility and immutable object version. Returns contentId, mediaUrl, expiresInSeconds (300). Resolve at playback time, never persist signed URL as identity.
- POST /v1/feed/events — same session/auth binding; events array (max 100), unique eventId, contentId, occurredAt, surface=music, eventType, watchedDurationMs. Existing exposure and deduplication checks. Android sends start, approximate listening duration, completion and explicit likes.
- Migration 031 expands the event surface and adds partial catalogue and event indices. Not applied.

Candidate retrieval -> eligibility -> bounded account/session history -> shared interest ranking (title/creator/topic, feedback, novelty/fatigue, follows) -> served-content ledger -> authorized delivery. Stateless API workers can be replicated against shared Postgres/object storage; use a shared cursor signing secret. Future: precomputed affinities, broader retrieval, ranked snapshot cursors, batched event aggregation, rights-authorized music ingestion, privacy/retention controls, load testing, offline feedback retry and web/iOS clients. Current ranking is bounded page ranking, not proven global scale. Native catalogue downloads require explicit download-rights policy; existing supported audio downloads and offline library remain. No new hosting cost or fabricated catalogue.

## Feedback and playback hardening
- Feed pages hydrate server-confirmed like/save/not-interested state via GET /v1/feed/feedback. Explicit feedback is reversible while the track is visible; UI updates after server acknowledgement. Saved tracks have a marker but a full standalone saved-music library is not yet implemented.
- Active native music queues retain the originating account identity and stop when it changes. Playback grants are requested for that identity. Listening checkpoints report cumulative active listening milliseconds instead of fixed chunks, with best-effort pause/end flush. Feedback is not yet durably retried offline. No migrations applied or runtime verification performed.
