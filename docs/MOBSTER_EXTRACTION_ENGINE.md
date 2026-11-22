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
- DirectMediaAdapter: native zero-extraction path for direct MP4-family, WebM, MOV,
  MKV, HLS, and DASH URLs.
- RedditPublicMediaAdapter: reads public Reddit post JSON and resolves Reddit-hosted
  progressive/HLS/DASH media without browser cookies or login bypass.
- PeerTubePublicMediaAdapter: reads the instance's documented public video API.
- PublicPageMetadataAdapter: resolves direct media URLs exposed by standard Open Graph,
  Twitter stream, HTML video/source or JSON-LD metadata; it does not execute scripts.
- YtDlpFallbackAdapter: generic compatibility fallback for providers that do not yet
  have a dedicated native adapter.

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

The engine is now wired into PlaybackStreamResolver while preserving the
resolver's single-flight locking, short-lived signed-URL cache, and force-refresh
behavior. Direct media and public Reddit-hosted video use native adapters. Other
provider pages still use the yt-dlp fallback until a dedicated adapter is added
and verified. This is a staged migration, not a claim that yt-dlp has been removed.

## Next implementation steps

1. Add native adapters for providers with documented, permitted public access
   methods; do not replace one generic extractor with another undocumented scraper.
2. Add adapter contract tests, Reddit public-response fixtures, concurrency tests,
   timeout/cancellation tests, and provider fallback tests.
3. Benchmark native-vs-fallback extraction latency, first-frame latency, timeout
   rate, fallback rate, and provider error rate on real devices and networks.

## Third-party extractor dependency policy

NewPipe Extractor is not bundled automatically. Its upstream project is licensed
under GPL-3.0 and currently lists YouTube, SoundCloud, media.ccc.de, PeerTube and
Bandcamp as supported sites. It is not a universal-web extractor. Do not add it
to the distributable app until the product's licensing/distribution model has
been explicitly reviewed. The existing yt-dlp bridge remains the broad public
compatibility fallback in the meantime.

Public playback extraction strips browser cookies and non-allowlisted credentials.
Cookies may be retained only for an explicitly user-started browser download,
encrypted at rest; they are not supplied to the playback extraction engine.
