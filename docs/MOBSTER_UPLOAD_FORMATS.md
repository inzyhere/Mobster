# Native gallery uploads (26 December 2026)

Dedicated catalogue uploads use independent entries per file. This applies to
My uploads and dedicated media imports. Create → Post and Photo instead use
[one ordered post](MOBSTER_CAROUSEL.md) for a batch.
Video and audio entry actions share the audiovisual picker. My uploads also
accepts images. Selected items are deduplicated by URI; each has its own title,
thumbnail, and removal action. One explicit rights confirmation covers the
reviewed batch. Uploads use the existing platform or selected creator-storage
route sequentially, retain unpublished selections on interruption, and never
send a batch as one catalogue entry. Recovery remains owner-bound.

Android canonicalizes common provider MIME aliases and known file extensions
for generic document MIME. The backend separately checks the actual bytes,
size, hash and immutable object identity; changing an extension cannot make
arbitrary content a media file. Public admission, TeraBox filename extensions,
delivery, moderation and native asset downloads share the format contract
defined in `backend/mobster/public_media_policy.py` and mirrored in
`MobsterUploadFormats.kt`.

Accepted containers: MP3, M4A, AAC/ADTS, FLAC, WAV, Ogg (recognized audio
identification packet), AMR/AMR-WB, MP4/M4V, MKV, WebM, MOV, AVI, MPEG-PS,
MPEG-TS, FLV, 3GP/3G2; supported images remain unchanged. This is container
admission, not a guarantee that every variation/codec is decodable on every
Android device. Unknown containers, DRM and unsupported codecs are not claimed
to work. A future compatibility-transcode fallback requires separate
implementation and device verification. Existing upload storage limits,
quotas, permissions, and creator-provider availability remain authoritative;
a large file can still exceed the limit even when its format is supported.

Verification: backend cross-component tests and generated silent audio /
solid-color video fixtures; actual Android picker, per-item thumbnail editing,
publication, playback, retry, account changes and cloud quota cases require the
combined signed APK and device test.

## Per-file limit (owner revision)

The global per-file processing ceiling is now **1 GiB (1,073,741,824 bytes)**
for both platform and creator-cloud uploads. Old valid configuration values
above this are clamped; unavailable or invalid configuration remains fail-closed.
Selection is independent of transfer eligibility, and the current storage policy
controls whether a file may be uploaded. Account quota, aggregate capacity,
provider file limits, and already-authorized recovering uploads are separate.
No quota increase, storage purchase, or change to existing media is implied.
