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

This increment adds the local packager and fixture tests, not an active
worker or streaming service. Before enabling HLS, add a durable storage
reservation and package inventory, verified upload and atomic publication,
exact-key retirement, authenticated manifest delivery and short-lived
segment grants. Then connect Media3 automatic selection to the actual
master playlist, retain Original and manual choices, and verify adaptive
switches on device. No worker activation, schema migration, deployment,
or paid service in this increment.
