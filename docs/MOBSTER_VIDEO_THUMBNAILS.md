# Uploaded video thumbnails

The existing optional backend worker can generate JPEG posters from verified,
immutable Neon video originals, including existing published uploads. It checks
the recorded size, SHA-256 and object version, runs FFmpeg against a local file
with network protocols disabled, re-encodes the frame, and verifies the private
poster after upload. Feed requests reuse existing publication and block checks
before returning a short-lived URL for the derivative. Original media delivery
does not depend on thumbnail generation.

Apply migration 067 in rehearsal before deployment. Enable
MOBSTER_ENABLE_VIDEO_THUMBNAILS=true only on an already configured worker after
checking storage and compute capacity. No new worker service is provisioned.
One candidate per minute; at most three generation attempts, with one-hour
retry delay. Default full-source processing cap is 128 MiB, configurable using
MOBSTER_THUMBNAIL_SOURCE_LIMIT_BYTES up to 512 MiB. This is a poster-worker
resource bound, not an upload restriction. Larger videos retain existing
client fallback. Posters are at most 640 pixels on either side and 256 KiB.

Before production enablement: implement derivative storage budget and cleanup
for detached or withdrawn sources, verify worker load and database lock
duration, and rehearse migration and tests. BYOS source extraction, profile
and upload-library thumbnail delivery, and direct on-device fallback upload
are outside this increment. The worker is off by default; no paid service,
migration execution or release is implied.
