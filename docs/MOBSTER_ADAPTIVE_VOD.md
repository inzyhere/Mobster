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

Still required: authenticated master and variant manifest delivery, short-lived
segment grants with source revalidation, Media3 adaptive selection and fallback,
and end-to-end verification. No live streaming endpoint is added by 073.
