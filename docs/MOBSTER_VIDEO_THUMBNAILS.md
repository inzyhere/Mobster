# Uploaded video thumbnails

The existing optional backend worker can generate JPEG posters from verified,
immutable Neon video originals, including existing published uploads. It checks
the recorded size, SHA-256 and object version, runs FFmpeg against a local file
with network protocols disabled, re-encodes the frame, and verifies the private
poster after upload. Feed requests reuse existing publication and block checks
before returning a short-lived URL for the derivative. Original media delivery
does not depend on thumbnail generation.

Apply migrations 067 and 068 in rehearsal before deployment. Enable
MOBSTER_ENABLE_VIDEO_THUMBNAILS=true only on an already configured worker after
checking storage and compute capacity. No new worker service is provisioned.
One candidate per minute; at most three generation attempts, with one-hour
retry delay. Default full-source processing cap is 128 MiB, configurable using
MOBSTER_THUMBNAIL_SOURCE_LIMIT_BYTES up to 512 MiB. This is a poster-worker
resource bound, not an upload restriction. Larger videos retain existing
client fallback. Posters are at most 640 pixels on either side and 256 KiB.

Before production enablement, verify worker load, database lock duration, migration and regression tests. BYOS source extraction and large-file server generation remain separate work. Shared Android NativePoster already covers published profile and upload-library cards with a bounded source fallback.

## Derivative lifecycle (068)

Each thumbnail reserves 256 KiB against the existing account and global platform storage budgets, before any object write. This deliberately conservative upper bound remains charged after ambiguous writes and even if the source is physically deleted. Existing rows are backfilled with their creator and charged the same maximum. No upload limits or provider settings are increased.

Set `MOBSTER_ENABLE_VIDEO_THUMBNAIL_CLEANUP=true` on the existing worker only after rehearsal. It examines one candidate per minute, marks stale or failed derivatives, waits 24 hours from first observation, and deletes only the exact deterministic poster key. A failed delete keeps the reservation. A terminal failed job retains a zero-byte tombstone while its source remains eligible so cleanup cannot restart its retry budget. Temporarily withdrawn content that returns to eligibility can recover its poster; grant issuance is suspended while marked stale. Both flags default to false. No bucket enumeration, original deletion, new worker provisioning, paid service or live activation is implied. Provider objects that were already orphaned before this ledger existed are not discoverable by this cleanup.

## Free WSGI deployment alternative
An opt-in demand relay can run the same existing poster job after a completed,
authorized thumbnail request, at most one job per 15 minutes per API process.
It remains disabled unless `MOBSTER_ENABLE_VIDEO_THUMBNAIL_RELAY=true` and
FFmpeg is installed. The free shared API relay admits at most 16 MiB source
files, requires a readable cgroup budget with at least 192 MiB free headroom
and 32 MiB temporary disk free, and defers work when capacity is unknown.
The existing database job lock, verified immutable original and quota
reservation remain mandatory. Larger videos retain the client fallback. Do not
enable it until runtime FFmpeg and resource capacity are confirmed; do not
enable both the relay and dedicated worker unnecessarily. No extra service
or deployment is created by the source change.
