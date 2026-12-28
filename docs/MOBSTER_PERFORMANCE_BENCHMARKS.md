# Mobster local performance benchmark protocol

Source instrumentation, not benchmark results. No remote telemetry, paid monitoring, identifiers, queries, cursor tokens or signed URLs are added by this metric stream.

## Collection

On an installed debug/test APK, clear Logcat before a controlled scenario:
```sh
adb logcat -c
adb logcat -v threadtime -s MobsterFeedMetrics:I MobsterPlaybackMetrics:D '*:S'
```

Capture at least 30 successful samples per surface and scenario (cold launch, warm tab return, successive append, Wi-Fi and metered connection; separate device classes). Keep logs local. For actual frame pacing and process memory, use Android Studio System Trace/Perfetto and `adb shell dumpsys meminfo` with the installed package. Do not infer display FPS from decoder dropped-frame counts.

## Metric semantics

- first_page_ms / append_page_ms: successful main feed response processing up to row merge (Home/Live excludes preceding cache read; Shorts includes page cache read; Music includes feedback hydration). Not actual first pixel or network-only latency. Compare within a surface.
- page_rows: accepted/added rows. page_error and page_cancelled: observed failure/cancellation counts, not a denominator for all requests. Stale responses and ancillary provider calls are not comprehensively counted.
- nav_cache_hit / nav_cache_miss: activity snapshot lookup outcomes. Calculate hits/(hits+misses) from cumulative counts for the same process.
- audio_start_ms: managed track selection to first isPlaying callback, including resolution. video_first_frame_ms: existing Home/full prepare and native Shorts activation to rendered frame; official embedded playback excluded.
- rebuffer_ms: completed post-start native buffering intervals observed by listeners; initial buffering is excluded where identifiable. Paused/incomplete intervals are not a comprehensive stall measure.
- dropped_frames: Media3 decoder-reported dropped frames on adaptive-quality-controlled players (not display jank or standby coverage).
- media_cache_bytes / upstream_bytes: cumulative cache-read and upstream-read bytes on the shared data-source path, including upstream manifests. Approximate byte share only, not a request-level cache-hit rate; audio standby bypasses this path.
- java_heap_used_bytes: JVM heap estimate at accepted main feed merges; excludes native/graphics/decoder allocations.

Each fixed surface/metric pair retains at most 128 recent samples, with cumulative count/sum and nearest-rank p50/p95; log first and every sixteenth sample. Percentiles cover the rolling window only, not an entire session. Restart the app between controlled scenarios.

## Targets to validate, not claims

Measure cold content visibility separately, p95 append readiness before tail, swipe-to-frame latency, audio transition latency, buffering share, rendered frame pacing and memory growth over 30 minutes. Compare single-player and standby-eligible conditions; report device/network and sample count. A 60 FPS target requires trace evidence. No benchmark run in this source checkpoint.

## Cache continuity checkpoint (December 28, 2026)

P0 separates refresh age from hard retention. Public provider-page metadata can
be rendered as stale for seven days, account-scoped native music metadata for
one day, and live state is never served stale (60 seconds maximum). This is
not a playback grant, a correctness/availability promise, or permission to
persist third-party media. Native artwork remains resolved from stable content
identity through the authorized derivative path, not a cached signed URL.
Unchanged scroll checkpoints cannot extend a persisted snapshot's age.

Home and Shorts no longer eagerly append when a fresh, populated disk
checkpoint is restored; existing near-tail prefetch still runs when required.
A stale checkpoint stays visible while discovery is revalidated, and failed
refreshes do not erase previous public page metadata. Native Home has a separate
bounded 60-second in-memory checkpoint scoped to the current navigation
account/session and matching publication/realtime revisions. Native grants and
continuation data never enter the disk checkpoint.

New local-only counters: disk_cache_hit, disk_cache_miss, stale_served. These
count snapshot reads, not pixels or network request hit rates. Measure time to
first *visible content* with Perfetto/device instrumentation, not these counters.
Reproduce: view Home/Shorts, exit, return after 16 minutes and after process
recreation without network; scroll to the previous item and verify stable
dimensions/anchor. Test account change, stale Live refusal, and successful
fresh revalidation. On a real device record network calls as well as visual
continuity. No device measurement is asserted by this source checkpoint.

Remaining architecture phases: normalized local entity/membership store,
Paging and reactive repositories for all destinations, versioned derivative
and media cache identities, durable mutation outbox and targeted realtime
patching, server conditional reads/projections and isolated SQL profiling.
Do not mark those phases shipped on the basis of this P0 change.

Native post photos and profile-grid images previously disabled both Coil
caches. After a fresh successful account grant, immutable original images
whose object path carries the expected asset UUID and verified SHA-256 may now
reuse a bounded Coil memory entry keyed by account/session, storage host,
content version and rendition. Rotating authorization query strings are not
cache keys. Private bytes are still never disk-cached, nonmatching or mutable
URLs fail closed, and every remount still performs authorization. This reduces
redundant image-byte transfers rather than claiming to eliminate grant calls.
Custom/rotating thumbnails need a separately verified derivative version.

### P1 local normalized checkpoint candidate (not full Paging UI migration)

Room 2.8.5 and Paging 3.5.3 with KSP 2.3.16 are pinned for the candidate;
exact build compatibility must be verified. The first vertical slice uses
feed_entities (account-scope + canonical media identity), feed_membership
(surface + ordered identity and route), and feed_checkpoints (anchor,
offset, discovery page, actual timestamp). No stored cursor or grants.
It imports legacy snapshots transactionally and removes the legacy copy
only after success. Only the normalized database is subsequently written;
a failed database open falls back to the old bounded cache for that session.
Scope changes purge prior records, and old in-flight writes are fenced.
Cold Home, Shorts and Music wait only for local hydration; no network
request can start before the snapshot is loaded. Existing ranking and
player ownership are unchanged.

Room stores up to 512 safe metadata rows per surface rather than 64 JSON
rows. Its DAO exposes a PagingSource, but the mixed feed, Shorts paging
and Music UI are not yet migrated to a reactive Pager/RemoteMediator;
the next phase must integrate each vertical slice, preserve mixed native
content and ranking, and prove retention, ordering and invalidation on
device before claiming offline-first coverage. Do not rewrite the
persistent player or explicit offline download index.
