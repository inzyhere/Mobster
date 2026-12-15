# Native uploaded-video quality renditions

Migration 072 adds a durable source-version/quality ledger. The opt-in worker
derives real lower-resolution H.264/AAC progressive MP4s from verified public
Neon originals. Quality labels represent the short image edge (including
portrait content); the original remains independent. No upscaling, synthetic
quality menu entries or remote URL transcoding. Candidate tiers: 144, 240,
360, 480, 720 and 1080, only when the original short edge exceeds that tier.

Generation checks original object version and full source SHA-256, probes
geometry and duration, strips metadata, preserves orientation and first
audio track, bounds FFmpeg execution, checks encoded geometry, codecs,
duration and size, and verifies the stored derivative bytes. It commits a
capacity reservation before remote writes. Output reservation is tied to
the bitrate and duration ceiling, capped at 64 MiB; successful storage
shrinks the reservation to the observed byte count. The existing account
and global storage budgets include renditions. Failures retain reservations
until reconciliation; cleanup uses exact derivative keys and a 24-hour
observed-stale grace period. No original deletion or bucket enumeration.

Initial worker scope: maximum 128 MiB input, two minutes of source duration,
one rendition per cycle, maximum 240-second encode, three attempts. These
are background processing bounds, not user upload or playback restrictions.
The short-edge rule skips equal-resolution re-encodes. Source audio is
mapped to stereo AAC and does not preserve alternate audio tracks or
embedded subtitle streams. Separate native captions remain independent.

Both MOBSTER_ENABLE_VIDEO_RENDITIONS and
MOBSTER_ENABLE_VIDEO_RENDITION_CLEANUP default false. Rehearse migration 072,
run real codec, lifecycle, and storage tests, check resource and provider
cost budgets before enabling. The worker uses existing infrastructure only;
no new service is provisioned. A quota shortage can delay work; full source
retrieval is repeated per tier, and simultaneous caption/rendition workers
may compete for CPU. No live delivery is exposed yet. BYOS generation,
longer sources, actual rendition grant API, adaptive HLS/DASH packaging
and Media3 quality switching are subsequent work. Do not expose a quality
until its derivative is ready and verified at delivery time.
