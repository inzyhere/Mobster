# Mobster Extraction Engine

## Architecture contract

The extraction layer is provider-neutral. Providers plug into a small adapter
contract rather than adding provider-specific branches throughout feed, player,
and download code.

The Android core defines:

- Request: source page, request headers, and force-refresh intent.
- Descriptor: normalized media URL(s), MIME type, delivery mode, headers, title,
  provider ID, and optional expiry.
- ProviderAdapter: provider matching and asynchronous extraction.
- ProviderRegistry: deterministic adapter ordering and duplicate-ID protection.
- Engine: bounded concurrent work, per-adapter timeout, cancellation propagation,
  invalid-result rejection, and provider circuit-breaker cooldown.
- DirectMediaAdapter: zero-extraction path for direct MP4-family, WebM, MOV, MKV,
  HLS, and DASH URLs.
- YtDlpFallbackAdapter: callback boundary that keeps yt-dlp behind the same contract.

## Resolution order

1. Validate an HTTP(S) source URL; reject malformed URLs and embedded user-info.
2. Match registered adapters by priority.
3. Resolve direct media without invoking a page extractor.
4. Try native provider adapters before the generic yt-dlp fallback.
5. Bound active extraction work (default: 3 concurrent requests).
6. Time out a slow adapter (default: 12 seconds), preserve coroutine cancellation,
   and reject descriptors without valid playable HTTP(S) URLs.
7. Temporarily cool down repeatedly failing adapters so one broken provider does
   not consume every extraction slot.

## Provider policy

Initial scope is publicly accessible, non-DRM media. This engine does not implement
DRM circumvention, credential theft, authentication bypass, or anti-bot evasion.
A provider adapter must use an access path permitted for the source. Search-result
visibility does not guarantee playback availability.

## Integration status

This is the first core layer. The existing PlaybackStreamResolver and Python
feed_bridge.py remain the active production path until this engine is wired into
that call chain and exercised by tests. This registry does not yet replace yt-dlp
or claim that native provider coverage has shipped.

## Next implementation steps

1. Wire the existing resolver through Engine while preserving signed-URL TTL
   caching and single-flight behavior.
2. Normalize the current Python bridge response into Descriptor.
3. Add and test one native adapter for a public, non-DRM source with a documented,
   permitted access method.
4. Add adapter contract, concurrency, provider fixture, and load tests.
5. Benchmark extraction latency, first-frame latency, timeout rate, fallback rate,
   and provider error rate on real devices and networks.
