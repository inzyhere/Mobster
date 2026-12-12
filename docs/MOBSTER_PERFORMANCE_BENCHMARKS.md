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
