# Mobster completion tracker

This tracker separates code implementation from verified behaviour. A pushed change is not a successful build or device test.

## Implemented in the feature branch; build/device verification pending

- Home discovery restores cached content, then on a genuinely fresh install starts with regional trending and entertainment queries. Approximate location is optional; locale-country discovery is the fallback when permission is declined or no recent location is available.
- Shorts discovery uses explicit short routes plus provisional unknown-duration indexed candidates, while rejecting known clips longer than three minutes. A populated feed continues past duplicate/empty provider pages with exponential backoff instead of stopping after three pages; an empty first-load still has a bounded retry limit.
- Home and Shorts carry creator channel IDs, profile URLs, avatars and available audience counts through their feed caches and search handoffs.
- Mobster-local creator follows remain available for non-YouTube sources.
- Connected YouTube accounts can subscribe/unsubscribe and like/dislike/clear ratings through the official YouTube Data API. The UI updates platform state only after API success.
- Connected YouTube accounts refresh public like and subscriber counts when each Home/Shorts page is loaded. This is page-load refresh, not a push-based real-time counter.
- Home inline fullscreen now requests landscape and restores the previous orientation; MainActivity handles orientation changes without recreating the feed. The fullscreen download action is wired to the existing download options sheet.
- External subtitle tracks are attached to Media3 items and the first available track is marked as default. This still requires device verification with sources that actually expose captions.
- Stream resolution routes through the integrated MobsterExtractionEngine, with native direct-media and public Reddit JSON adapters, shared in-flight/cache reuse, signed-URL expiry-aware TTL, HLS/DASH manifest handling, progressive fast-start selection for short clips and one retry after recoverable Shorts stream failures.
- yt-dlp remains the generic fallback for provider pages without native adapters. AVC/H.264 is preferred before VP9 when compatible choices exist; VP9 remains a fallback rather than being globally disabled.
- Media3 Home/Shorts preload managers reuse prepared sources, share a disk cache, and adjust preload depth for network/memory/Data Saver conditions.
- Playback telemetry records resolver latency, cache/preload events, first-frame timing and rebuffering.
- Durable downloads include queue controls, scheduling, Wi-Fi transport constraints, resumable range downloads and the native BitTorrent engine.

## Extraction engine status

- The provider-neutral Kotlin engine is integrated into PlaybackStreamResolver.
- Direct media and public Reddit-hosted video use native adapters. Reddit's adapter uses public post JSON only and does not import cookies or bypass account gates.
- The generic yt-dlp fallback remains active for providers without native adapters. Removing it before replacing its coverage would break provider playback.
- NewPipe Extractor remains excluded pending an explicit GPL-3.0 licensing decision.
- Bounded concurrency, adapter timeouts, cancellation propagation, invalid descriptor rejection and circuit-breaker handling are implemented; integration tests and real provider fixtures remain outstanding.

## External/platform limitations

- Instagram, Facebook, TikTok and other platforms do not share a common public follow/like API. Their generic Mobster Follow and Like actions remain local unless a platform-specific approved API integration is added.
- YouTube does not expose a feed-wide push stream of like/subscriber counts through this integration. Counts are refreshed on feed-page load; hidden statistics remain unavailable.
- A search result is not proof that the source exposes a playable stream. DRM, private/login-gated media, anti-bot challenges and provider changes remain source-controlled.
- NewPipe Extractor has not been added. Its GPL-3.0 obligations need an explicit licensing decision before it can be linked into the distributed app.

## CI runner allocation status

- The Android workflow now runs on pushes to `feature/mobster-discovery-feed` as well as `main`, and prints the certificate from the APK actually produced after the build.
- Latest inspected push run: https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/44947400334. Its job completed in about three seconds with `runner_id=0`, an empty runner name and `steps=[]`. No checkout, test or Gradle task ran. This is a hosted-runner allocation/billing/account-policy issue until GitHub provides an annotation or assigns a runner; changing app source cannot fix a job that never starts.
- Check the account's Actions included compute balance, billing status, repository Actions policy and GitHub Status. If those are clear and runner allocation still fails, send GitHub Support the run and job IDs. Do not add a payment method or increase a spending limit unless the user explicitly chooses to enable paid usage.

## Still requiring external verification

1. Run a fresh Android build and Python test suite after the latest changes. The latest inspected GitHub Actions job fails before runner allocation and has no steps or log blob; it does not identify a source compilation error. The earlier Codespaces build predates these latest changes.
2. Verify the configured Google OAuth Android client against the exact installed APK's application ID and signing SHA-1, and confirm the YouTube Data API is enabled in that Cloud project. Do not create a replacement client blindly.
3. On a physical Android device, measure first-frame latency and swipe transition latency across Wi-Fi, metered mobile data, low-memory conditions and Data Saver.
4. Verify provider-specific HLS/DASH manifests, progressive files, signed URL refresh and cache reuse with real source URLs.
5. Exercise pause/resume/retry/schedule/Wi-Fi-only and BitTorrent recovery across app restarts and Android process death.

## Acceptance targets

- Home and Shorts must not display a false successful subscription/like when the platform API rejects the action.
- The feed must never claim a fixed first-frame guarantee for arbitrary providers.
- No media/cache/engagement change is considered verified until a successful build and physical-device test are recorded.
