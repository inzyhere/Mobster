# VidMate-to-Mobster implementation map

This document turns the static findings in VIDMATE_REVERSE_ENGINEERING.md into an implementation sequence. It is a clean implementation plan, not a claim that VidMate's private backend or proprietary source has been recovered.

## What is reusable as an engineering pattern

| VidMate subsystem | Verified client-side pattern | Mobster direction |
|---|---|---|
| Home | Heterogeneous card response, card normalization, sorting and ad interleaving | Keep a typed feed-card layer; keep video metadata separate from resolved streams |
| Shorts | Paginated list, per-item detail/player metadata, cache, engagement calls | Fetch cards first; enrich only active/next items; keep provider cursor and engagement state separate |
| Player | Media3/ExoPlayer, persistent playback service, Cronet datasource, cookies/ranges | Keep MediaSessionService; evaluate Cronet upstream only after a compile-tested adapter exists |
| Extractor | UtProxyCenter + UtProvider host contract | Prototype a narrow metadata/stream-info adapter in isolation; don't load the entire plugin into the main app first |
| Downloads | Multi-part HTTP ranges, per-part validation/recovery, merge state | Port the observable state machine into Mobster's queue with explicit HTTP 200/no-range fallback |
| BitTorrent | Binder service contract, torrent models, tracker config; engine internals not isolated | Use a real maintained BitTorrent library after license/security review; don't mistake VidMate's parcel models for an engine |

## Implementation order

### 1. Keep the Mobster feed provider boundary
- Discovery providers return normalized candidate metadata: provider, canonical page URL, title, thumbnail, creator, duration, publish time, and provider cursor.
- A candidate is not playable until a resolver returns a media source distinct from the original page URL.
- Keep source-specific authentication/cookies scoped to the provider and local device.
- Rank only on signals actually available. Do not fabricate views, likes, or personalization features absent from public search results.

### 2. Make Shorts a staged pipeline
1. Read the next page from each configured provider.
2. Merge/dedupe candidates and render cached metadata immediately.
3. Enrich player metadata for the visible item and one or two upcoming items only.
4. Start playback only after a valid media source has been resolved.
5. Send like/comment/watch events only through provider-supported APIs and confirm remote success before presenting a synced state.
6. Persist per-provider pagination cursors and cache expiry; isolate a failed provider so it cannot block the whole feed.

### 3. Preserve player/service separation
- The playback service owns the current media item, queue, audio focus, notification and MediaSession state.
- The Compose player owns controls and presentation.
- Use a DataSource.Factory abstraction so Cronet can be tested behind the existing default HTTP implementation.
- Cronet must preserve request headers, cookies, byte ranges, redirects, cancellation and Media3 error mapping. Do not switch the default transport until tests cover these cases.

### 4. Isolate extractor research
A VidMate-compatible extractor bridge would need, at minimum, implementations for context, HTTP requests, preferences/config, persistent storage, JS/WebView execution, sign/token data and message-broker callbacks. Start with one public test URL and one getVideoInfo(Detail) call in an isolated module. Do not merge it into production until it works on a real Android device, survives process recreation, and has a clear dependency/license inventory.

### 5. Port download semantics independently
- Model each HTTP part with requested byte range, expected length, file offset, current bytes and state.
- Validate 206 Partial Content and Content-Range; if a server returns 200 OK, discard parallel-range assumptions and restart as a single stream rather than corrupting the output.
- Recover missing/truncated part files and reconcile total size before merge.
- Keep audio/video/subtitle tracks as separate task artifacts until a verified mux step succeeds.
- For BitTorrent, select a real library and explicitly test magnet parsing, metadata fetch, tracker/DHT discovery, piece verification, selected-file priorities, pause/resume, storage permissions and process death.

## Exit criteria before calling the port complete
- Home and Shorts load more than one provider and keep loading when one provider fails.
- Every card has either a real thumbnail or a deliberate placeholder; no source webpage is passed to Media3 as a stream.
- Playback is verified for each claimed provider with public and authenticated test cases, with failures reported honestly.
- Playback state survives backgrounding and process recreation within Android's execution rules.
- Downloads survive network changes, app restarts and partial-file recovery; parallel range behavior is tested against servers with and without range support.
- BitTorrent tests verify actual peer transfer and piece hashes, not merely task creation.
- The final APK is built by CI, its artifact is checked, and the installed build is tested on a physical device.

## Current evidence boundary
Static APK analysis has identified VidMate's client models, service operation names, host dependencies and several call paths. It has not recovered the server-side recommendation algorithm, proven that VidMate endpoints remain live, recovered the complete torrent engine, or validated a transplanted component at runtime. The Mobster work should proceed through compatible interfaces and independently implemented behaviour unless and until a component's reuse rights, dependency closure and runtime operation are all verified.

## Cronet feasibility check (current AndroidX API research)

Mobster currently declares Media3 1.6.1 and does not declare `media3-datasource-cronet` or a Cronet engine provider. AndroidX publishes a separate `androidx.media3:media3-datasource-cronet` artifact; its current `CronetDataSource.Factory` requires an instantiated `org.chromium.net.CronetEngine` and an `Executor`. The current API documentation says not to use Cronet when a suitable engine is unavailable; use `DefaultHttpDataSource` in that case. The old fallback-factory constructor path is deprecated/removed in current Media3 docs.

This means adding only the Media3 Cronet adapter is insufficient. Mobster must choose between a bundled Cronet provider (larger APK/native payload) and a Play-services/provider-dependent engine (smaller app but not guaranteed on every device). Because Mobster prioritizes a lightweight APK, keep the existing DefaultHttpDataSource path as the baseline and prototype Cronet behind a runtime-availability check before making it a production dependency. Do not bump the entire Media3 stack solely for this experiment; first compile-test the adapter against the project's pinned 1.6.1 version and measure APK size.
