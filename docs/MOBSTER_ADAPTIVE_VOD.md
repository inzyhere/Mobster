# Adaptive native VOD packaging

The HLS packager builds actual independently decodable MPEG-TS video variants
from a verified local original. It uses a common 30fps timeline, aligned
four-second keyframes, H.264 and optional AAC audio. It rejects inconsistent
dimensions, mismatched segment timestamps, invalid or nonlocal playlist URIs,
missing keyframes, excessive output, and incomplete VOD timelines. Every
object receives a SHA-256 and byte count. The master advertises actual
dimensions and a conservative measured peak muxed bitrate. At least two
real variants are required; the original progressive source remains intact.

Initial scope follows the existing progressive rendition worker: 128 MiB
input and 120 seconds of video. It accepts the supported short-edge tiers
144, 240, 360, 480, 720 and 1080 only up to the original resolution. The
package has a 192 MiB validated output bound, checked after each variant,
and 240-second encoding timeout per tier. The initial CFR conversion can
change source frame rate; alternate audio and embedded subtitle streams
are not retained. The caller must own a private scratch directory, verify
the original before packaging, and remove partial files on failure.


## Storage and automatic packaging (073)

Migration 073 retains a source-version-bound package ledger even when an original
is physically deleted. The worker claims one package across instances, verifies
the original, encodes locally, and commits the exact inventory and actual-byte
reservation against existing account and platform budgets before uploading any
object. All stored bytes are read back and hashed; only the complete package
becomes ready. Original media is untouched. The worker stages segments first
and the master last. It does not issue any public URLs.

An expired or interrupted staging job becomes failed; its reservation and
complete planned inventory are retained, including ambiguous writes. A failed
staging package is not retried automatically over the same keys. Local encode
failures can retry up to three times; lack of quota defers processing without
consuming attempts. Cleanup marks stale or failed packages, waits 24 hours,
commits irreversible retirement before deleting a ready package, and removes
one exact inventory object per cycle. Capacity is released only after all
known objects have been deleted. Failed packages for still-eligible originals
retain a zero-byte tombstone for operator review.

Both MOBSTER_ENABLE_HLS_PACKAGING and MOBSTER_ENABLE_HLS_CLEANUP default false
and run on the existing rendition worker lane. Migration rehearsal, actual
provider readback and deletion behavior, CPU/scratch capacity, and regression
tests must pass before activation. Initial bounds are unchanged. Storing both
progressive and HLS renditions can duplicate storage and encoding costs.
A full 192 MiB package may be impractical under small free quotas. The worker
does not guarantee free provider capacity or handle BYOS sources yet.

Authenticated adaptive VOD delivery and Android player integration are implemented below; end-to-end verification remains pending.


## Authorized adaptive delivery

Set MOBSTER_ENABLE_HLS_DELIVERY=true and MOBSTER_HLS_PUBLIC_ORIGIN to the
configured HTTPS Mobster API origin (no path) only after rehearsal. The
existing authenticated native asset/post grant accepts adaptive=1 and includes
an optional adaptive object (master URL, MIME type, expiry), in addition to
the original progressive grant and optional captions. Missing HLS never
invalidates ordinary playback. Only ready, complete packages matching the
current verified Neon original are eligible.

The master URL contains a domain-separated signed bearer capability binding
package, asset, viewer, exact post/catalogue context and expiry. No account
bearer or storage credential is embedded. Each master, variant and segment
request reuses original delivery authorization, current source identity,
active viewer and block checks. Manifests are reconstructed from the validated
inventory with relative references. Each requested segment must be present,
not deleted, and match its recorded object-version fingerprint. The API
returns a 307 redirect to a private signed storage URL instead of relaying
segment bytes. Manifest/redirect responses are private and noncacheable.

Capabilities expire after 300 seconds; segment grants last 60 seconds and
cannot outlive the parent capability. This is a media-grant lifetime, not a
login/session limit. The client has bounded error-triggered grant refresh without prompting the user to sign in again when the existing account session is valid. Proactive renewal is not implemented.
A previously issued segment URL may remain usable until its short expiry.
Signed capabilities are bearer URLs (not encrypted); redact capability paths
from access logs, analytics and error reporting before activation. Neither
storage nor HLS URLs should be placed in persistent client caches.

Initial API protections: 120 HLS requests/minute per client address and
1,200/minute globally, with fail-closed rate limiting. These are provisional
request budgets, not an assertion that free infrastructure can sustain that
load. Per-segment database and source/object HEAD checks require load testing
and optimization. No production flags or provider settings were changed.
No new migration. Android adaptive playback and error-triggered recovery are integrated, but not device-tested.


## Android adaptive playback

Native video resolution requests an optional adaptive grant by default. A master
is accepted only from the configured HTTPS account API origin, with the native
HLS path, expected MIME type and bounded grant lifetime. Missing HLS falls back
to the original. Audio-only resolution remains progressive. The quality sheet
offers Auto only when the backend returns a valid master, and Original and
verified progressive renditions remain independently selectable. Media3's HLS
adaptive track selection uses actual manifest representations and the existing
bandwidth/decoder guard. Native HLS requests bypass disk caching, and native
playback restoration persists only the stable reference, not the grant URL.

Regular/fullscreen and active Shorts recovery request fresh grants through the
current account session, retaining the captured playhead, play/pause and volume
where the existing player handoff supports it. Recovery is bounded: retry the
current quality, then fall back to Original. A failed or withdrawn grant is not
a reason to bypass authentication. Reopening an expired stream can buffer;
seamless renewal, background service-only recovery, account-switch behavior
and actual adaptive track transitions still require device and load testing.

Activation remains disabled. Before enabling production, verify migrations,
provider storage, rate limits, capability log redaction, Android compilation,
device playback and recovery. No paid service, deploy or APK is part of this
increment.
