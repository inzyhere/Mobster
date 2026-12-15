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
may compete for CPU. Authorized progressive rendition grants and the regular/fullscreen player selector are integrated. BYOS generation, longer sources, adaptive HLS/DASH packaging are subsequent work. Native Shorts manual switching is also integrated. Do not expose a quality
until its derivative is ready and verified at delivery time.


## Native playback quality API

Existing authenticated asset and post media grants accept `qualities=1` for
a verified list of available derivative metadata without derivative URLs.
`quality=144` (or another supported tier) returns a fresh exact-tier grant
only after original media authorization, source-version and rendition-version
verification. The response includes selectedQuality; an unavailable tier
returns the original with selectedQuality=0. Android preflights the requested
quality before replacing the active source, and preserves playhead, play/pause,
volume and track selection through the existing recovery mechanism. Original
is explicitly selectable. Captions are delivered using the existing optional
caption payload. Quality choices are loaded on demand, not on initial playback.

No adaptive bitrate claim is made for independently encoded MP4s. The initial
native regular/fullscreen selector has no automatic quality switching.
Shorts uses the coordinator-aware handoff described below. Quality choice persistence across a new
playback resolution is not yet implemented. Tests and Android runtime
verification remain pending.


## Native Shorts selection

The active native Shorts item exposes Video quality in its existing More menu.
The shared selector fetches verified options, then preflights an exact fresh
grant before touching the player. Account changes and inactive pages dismiss
the sheet. The coordinator confirms active item and feed index, rejects live
or unseekable sources, saves playhead, play/pause, volume and text selection,
replaces the registered source and prepares it at the saved position even
while paused. The current tier follows the retained registered source.
No fake choices are inserted and external provider behavior is unchanged.

This is a manual progressive-source handoff, not seamless ABR. Buffering is
possible. Post-grant decoder/network failure still uses the existing Shorts
recovery path; that path can fall back to the original and does not yet
guarantee the previous position. Full player handoff, expired grants, account
changes, paused swaps, standby cleanup and actual device playback must be
verified on Android. No automated Android runtime test was executed.
