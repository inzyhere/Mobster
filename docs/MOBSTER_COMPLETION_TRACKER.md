# Mobster completion tracker

This tracker separates code implementation from verified behaviour. A pushed change is not a successful build or device test.

## Implemented in the feature branch; build/device verification pending

- Home discovery automatically starts with `popular videos` and uses cached-feed fallback, provider diagnostics, pagination and bounded empty-page retries.
- Shorts discovery uses explicit short routes plus provisional unknown-duration indexed candidates, while rejecting known clips longer than three minutes.
- Home and Shorts carry creator channel IDs, profile URLs, avatars and available audience counts through their feed caches and search handoffs.
- Mobster-local creator follows remain available for non-YouTube sources.
- Connected YouTube accounts can subscribe/unsubscribe and like/dislike/clear ratings through the official YouTube Data API. The UI updates platform state only after API success.
- Connected YouTube accounts refresh public like and subscriber counts when each Home/Shorts page is loaded. This is page-load refresh, not a push-based real-time counter.
- Stream resolution has a direct-media fast path, shared in-flight/cache reuse, signed-URL expiry-aware TTL, HLS/DASH manifest handling, progressive fast-start selection for short clips and one retry after recoverable Shorts stream failures.
- Media3 Home/Shorts preload managers reuse prepared sources, share a disk cache, and adjust preload depth for network/memory/Data Saver conditions.
- Playback telemetry records resolver latency, cache/preload events, first-frame timing and rebuffering.
- Durable downloads include queue controls, scheduling, Wi-Fi transport constraints, resumable range downloads and the native BitTorrent engine.

## Extraction engine foundation added

- Added a provider-neutral Kotlin extraction contract with request/descriptor models, adapter interface, deterministic registry, and direct-media adapter.
- Added bounded extraction concurrency (default 3), per-adapter timeout (12 seconds), coroutine cancellation propagation, invalid descriptor rejection, and per-provider circuit-breaker cooldown.
- Added a yt-dlp fallback adapter boundary so native provider adapters can be prioritized without coupling provider code to Chaquopy.
- Added architecture documentation and explicit public/non-DRM access boundaries.
- This foundation is not yet wired into PlaybackStreamResolver. Existing resolver and Python feed bridge remain active until integration and tests are complete.

## External/platform limitations

- Instagram, Facebook, TikTok and other platforms do not share a common public follow/like API. Their generic Mobster Follow and Like actions remain local unless a platform-specific approved API integration is added.
- YouTube does not expose a feed-wide push stream of like/subscriber counts through this integration. Counts are refreshed on feed-page load; hidden statistics remain unavailable.
- A search result is not proof that the source exposes a playable stream. DRM, private/login-gated media, anti-bot challenges and provider changes remain source-controlled.
- NewPipe Extractor has not been added. Its GPL-3.0 obligations need an explicit licensing decision before it can be linked into the distributed app.

## Still requiring external verification

1. Obtain a successful Android build and Python test run. Current GitHub Actions failures have no runner steps or log blob, so they do not identify a source compilation error.
2. Verify the configured Google OAuth Android client against the exact installed APK's application ID and signing SHA-1, and confirm the YouTube Data API is enabled in that Cloud project. Do not create a replacement client blindly.
3. On a physical Android device, measure first-frame latency and swipe transition latency across Wi-Fi, metered mobile data, low-memory conditions and Data Saver.
4. Verify provider-specific HLS/DASH manifests, progressive files, signed URL refresh and cache reuse with real source URLs.
5. Exercise pause/resume/retry/schedule/Wi-Fi-only and BitTorrent recovery across app restarts and Android process death.

## Acceptance targets

- Home and Shorts must not display a false successful subscription/like when the platform API rejects the action.
- The feed must never claim a fixed first-frame guarantee for arbitrary providers.
- No media/cache/engagement change is considered verified until a successful build and physical-device test are recorded.
