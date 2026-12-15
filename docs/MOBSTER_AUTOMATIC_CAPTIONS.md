# Native automatic captions

The optional worker processes verified published Neon video originals,
including existing uploads, independently of publication. It extracts
mono 16 kHz PCM audio locally, invokes whisper.cpp with language auto detection
and translation disabled, validates multilingual-model output, and persists a
version-bound UTF-8 WebVTT track in PostgreSQL. No audio is sent to an AI API.
A database lease serializes inference and allows retry after interruption.
The video stays playable while captions are pending or unavailable.

## Rehearsal and activation

Migrations 069 and 070 are required. On an existing suitable worker, install a compatible
whisper-cli binary and a multilingual model (not an English-only .en model).
Set MOBSTER_WHISPER_BIN and MOBSTER_WHISPER_MODEL to the local binary and model,
then explicitly enable MOBSTER_ENABLE_VIDEO_CAPTIONS=true after testing. No
model download, paid API, new service or deployment is performed automatically.
Check CPU and RAM before enabling; a free Render instance is not guaranteed to
have sufficient resources. The feature defaults off.

Initial bounds: one active inference lease across workers, 128 MiB source,
60 minutes of extracted audio, two CPU threads, 900-second inference timeout,
three attempts per five-minute window, maximum 256 KiB WebVTT per video. These are caption processing
limits, not upload limits. Sources beyond 60 minutes remain unsupported by this worker.
Audio-free videos and all-zero PCM windows bypass inference. Silent or noisy
audio can cause ASR hallucinations; the no_speech state means no accepted cues,
not a validated speech detection verdict. Mixed-language speech may be assigned
one dominant track language; code switching and Urdu/Hindi accuracy require
real fixture testing. Transcripts are machine-generated, not verified text.

Still required: durable BYOS transcription, lifecycle pruning of withdrawn tracks, aggregate
caption storage/compute budgeting, and migration and model inference rehearsal.
Do not activate production before those gates are addressed.


## Playback delivery

Authenticated native asset and post grants accept the optional query
`caption=1`. The original media must resolve first. Ready captions must match
the verified source digest and object version; source eligibility, active viewer
and block relationships are rechecked. Caption query failures are isolated in
a savepoint; a missing track does not stop media playback.

Android requests this payload only on native playback resolution, not thumbnail
requests or external extractor calls. The original-language WebVTT is carried
in memory and attached as a bounded inline Media3 subtitle track, selected by
default on new playback with the existing CC toggle and track selector.
Inline data bypasses the shared playback disk cache. Existing external subtitles
remain unchanged. Captions that finish after playback starts appear on the next
fresh resolution, not by interrupting active playback. Full Media3 runtime tests,
account-switch behavior, caption-specific failure handling and actual inference
remain to be verified before activation.


## Resumable long-video processing

Migration 070 retains a version-bound processing checkpoint, absolute offset,
partial WebVTT and dominant-language weights. Five-minute PCM windows are
processed one at a time. The retry budget resets after a successfully committed
window. Only a complete track is delivered to viewers; source changes discard
old checkpoints. Tracks exceeding the existing delivery budget are marked
unsupported rather than truncated.

The worker currently re-downloads and verifies the immutable original and
re-decodes bounded PCM for each window. This trades throughput for restart
recovery and avoids durable temporary audio storage. The 128 MiB source limit
still applies. Mixed-language windows can detect different languages; the final
track label reflects the dominant window-weighted language. Boundary-word
accuracy, media timestamp alignment for unusual edit lists, model inference,
long-video load and migration behavior need real-fixture verification.
BYOS generation is not enabled: provider-approved, version-bound and budgeted
source retrieval must be integrated separately. No changes to creator consent,
provider configuration or billing are made by this increment.
