# Native automatic captions

The optional worker processes verified published Neon video originals,
including existing uploads, independently of publication. It extracts
mono 16 kHz PCM audio locally, invokes whisper.cpp with language auto detection
and translation disabled, validates multilingual-model output, and persists a
version-bound UTF-8 WebVTT track in PostgreSQL. No audio is sent to an AI API.
A database lease serializes inference and allows retry after interruption.
The video stays playable while captions are pending or unavailable.

## Rehearsal and activation

Migrations 069–071 are required. On an existing suitable worker, install a compatible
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

Still required: Backblaze B2 and other BYOS provider support, lifecycle pruning of withdrawn tracks, aggregate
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

The worker reuses the verified immutable original and decoded PCM for up to three five-minute windows in one private temporary directory. Each window commits a checkpoint and renews the lease before another begins. A subsequent batch or restart retrieves the source again. The 128 MiB source limit
still applies. Mixed-language windows can detect different languages; the final
track label reflects the dominant window-weighted language. Boundary-word
accuracy, media timestamp alignment for unusual edit lists, model inference,
long-video load and migration behavior need real-fixture verification.
TeraBox generation is supported by the separately approved source adapter described below. Backblaze B2 remains unavailable in this worker until provider-specific read and cost evidence is established. No changes to creator consent,
provider configuration or billing are made by this increment.


## Creator-owned caption source (071)

Migration 071 introduces a common internal source view, binding platform and
TeraBox originals to the exact publication, content hash, version, owner,
authorized connection and healthy storage record. Caption delivery also
uses this view, after the original media grant. No credentials enter the
view or client caption payload.

TeraBox processing remains disabled unless existing provider configuration
is valid, the creator subject is approved, and the operator explicitly
sets MOBSTER_TERABOX_CAPTION_PROCESSING_APPROVED=true after confirming
provider permission and spending controls for background transcription.
The worker reuses the original transfer adapter and its shared relay budget;
it verifies full source bytes against the published SHA-256 and rechecks
source identity. No new storage connection or provider access is activated.

MOBSTER_CAPTION_DAILY_SOURCE_BYTES defaults to 268435456 (256 MiB).
The configured ceiling is 2 GiB per UTC day; set zero to pause processing.
This is a separate conservative background source-read reservation, not
a user upload, playback, account or session restriction. Failed or interrupted
transfers remain charged. The TeraBox relay limit still applies independently.
Each batch charges one full source retrieval against the daily budget. The next batch retrieves the source again; no persistent local audio cache or cross-account reuse is allowed. A provider metadata or source eligibility failure stops the batch.
Rehearse the migration and real provider/model behavior before enabling.


### Bounded source reuse

A single batch handles at most three consecutive five-minute audio windows.
The same verified source and PCM are reused only within the batch, saving up
to two redundant full downloads and PCM decodes. Original platform object
identity is rechecked on each window; TeraBox rechecks owner authorization and
provider identity before cached-source reuse. Publication and current source
identity are checked before saving every checkpoint. Shutdown requests stop
at the next committed window. A lost/expired lease prevents further windows.

A normal exit removes the temporary directory; abrupt host termination can
leave temporary files until host cleanup. The worker requires enough local
scratch space for the original and bounded PCM. No source-size, caption-length,
provider or daily traffic limits are raised. Source reuse does not imply
verified ASR accuracy, throughput on a free host, or production activation.
