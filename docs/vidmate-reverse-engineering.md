# VidMate 6.0302 static reverse-engineering notes

**Status:** APK verified; host APK decompiled; embedded Shadow plugin recovered. Apktool produced the plugin's complete Smali/resources; JADX generated Java for most classes but reported 267 decompilation errors. Feature analysis is ongoing; the first two Mobster parity improvements are implemented on the feature branch and awaiting Android build verification.

## Binary identity

- Candidate file: `vidmate_v6.0302_20260911110128_encrypt.apk`
- Android package from decoded manifest: `com.video.fun.app`
- Host application class: `com.nemo.vidmate.MyApplication`
- Plugin version in bundled config: `60302`
- APK size: `35,305,241` bytes
- APK SHA-256 (verified on runner): `4fe910de0ad764db6ef78a2dbba2ecebf2a60073c32a97228c4ebf9302d41ed2`

## Verified host/plugin architecture

This is not a monolithic APK. The host embeds Tencent Shadow as a dynamic plugin host. The manifest declares proxy activities for the plugin's main, search, browser, detail, share-webview, and player screens. The host delegates these activities to the plugin runtime.

Relevant host code recovered by JADX:

- `com.nemo.vidmate.update.b` — main-process plugin initialization workflow.
- `com.tencent.shadow.core.manager.installplugin.PluginConfig` — parses plugin config, part keys, file name, hash and version.
- `com.tencent.shadow.core.manager.installplugin.UnpackManager` — plugin unpack/install support.
- `com.tencent.shadow.core.manager.installplugin.encrypt.DecryptManager` — selects decryptor by configured encryption type.
- `S1.e` — registers the VidMate decryptor and coordinates use of the bundled plugin.
- `I1.a` — implementation of the host-registered `xor` decryptor.
- `com.nemo.vidmate.update.b.f(...)` — copies the configured embedded asset to a temporary APK, decrypts it, installs the plugin and updates the plugin config.

The host's plugin manager uses the `vidmate` part key and Tencent Shadow's plugin class loader. The plugin runtime can load its classes and components without declaring all of them as normal host application components.

## Embedded plugin recovery

The host's `assets/config.json` identifies the plugin:

```json
{
  "plugins": [{
    "partKey": ["vidmate", "remote", "core"],
    "pluginVersion": "60302",
    "apkName": "4672692053",
    "hash": "597C1F34C580CB607F79A957A42DCF60",
    "abi": "arm-v78a",
    "encryptType": "xor",
    "encryptParams": "1207"
  }]
}
```

The host decryptor applies a repeating single-byte XOR key derived from the integer `encryptParams`. Its low byte is `1207 & 0xff = 0xB7`.

Applying that transformation to `assets/4672692053` produces a valid APK/ZIP:

- ZIP integrity test: passed (all 4,930 entries checked).
- Decrypted payload MD5: `597C1F34C580CB607F79A957A42DCF60`, matching the MD5 recorded in VidMate's own config.
- Decrypted payload SHA-256: `24f6f998e6d987634f92ffc878744946d6cef6d4f46788c7b01298c1bc2f5534`.
- Primary DEX files: `classes.dex`, `classes2.dex`, `classes3.dex`, `classes4.dex`, `classes5.dex`.
- Additional DEX in plugin assets: `assets/ht_resource/app_dex_10000020.dex`.
- Native libraries include `libvidmatecodec.so`, `libapkpatch.so`, `libun7z.so`, `libmmkv.so` and other vendor/runtime libraries.

This confirms that the large encrypted host asset is the actual feature plugin, not random data or a plain media cache.

## Browser and extraction architecture (verified in plugin code)

### Built-in browser and media handoff

The plugin's browser is a WebView-based browser (com.nemo.vidmate.browser.PageBrowserJS) with cooperating capture paths:

- A DownloadListener receives browser downloads, examines MIME type and filename/extension, and forwards eligible direct downloads to VidMate's download manager.
- The WebView client listens to navigation and page lifecycle events.
- On completed pages it injects a JavaScript check named vid_mate_check(); the browser bridge can set whether a page has a downloadable item and run page-specific injected scripts.
- shouldInterceptRequest has URL-string and WebResourceRequest variants. Requests can be handed through a content-interception layer before falling back to WebView's normal request handling.
- The browser carries page context into extraction/download, including the referring page URL and WebView user-agent. Extracted VideoItem records are augmented with source/page metadata before presentation or queueing.
- Browser downloads and embedded media extraction are separate routes: normal attachment/file downloads use DownloadListener; embedded/streaming media uses page-specific JavaScript and the get-video client.

This is an app-owned WebView with VidMate-controlled scripts and interceptors, not unrestricted capture of every browser's traffic.

### Format discovery and playlist selection

- VideoGetInfoClient builds a list of VideoItem variants from the current extractor result model.
- It preserves source metadata such as referrer, origin page, extractor context and user-agent on each item.
- The UI can select one or multiple format entries. Selected entries are added to the download manager, and existing paused/failed tasks can be resumed rather than silently duplicated.
- PlayListGetInfoClient is a dedicated multi-item path. It resolves each playlist entry against available item/format models and can return multiple downloadable items.
- The browser can also submit an ordinary direct media URL to the same task manager without a site-specific playlist result.

### Extractor service boundary

The feature APK contains a separate extractor service implementation under com.heflash.feature.extractor:

- ServiceClientImpl delegates named service calls into the extractor service context.
- The API layer exposes host services for HTTP requests/responses, data-source calls, stream-format lookup, configuration, network/environment data and logging/events.
- HostDataSourceService is wired back to VidMate's native IUtInterface.requestData bridge. At least part of the extractor stack uses an app-controlled service/data backend; it is not just a self-contained list of hard-coded site extractors.
- The bridge's named request surface includes search, video/shorts lists, playback initialization/player information, related/next video, playlist detail and trending/explore data.
- A separate DexClassLoader path checks for ServiceClientImpl, indicating support for an additional dynamically loaded extractor/player component. The full remote module behaviour remains unverified.

The extractor package is heavily obfuscated. JADX's Java output is partially incomplete, so opaque method bodies and call graphs require Smali cross-checking.

## Download manager and media processing (verified)

VidMate has a task manager and service boundary rather than handing every selected format directly to one foreground request:

- DownloadService is a bound/foreground service. Main and remote processes use separate manager implementations and callback delivery.
- com.nemo.vidmate.download.service.aaaa is the central coordinator. It persists unfinished and completed task lists in separate stores (vl and vlDone) and reconstructs task state on startup.
- Task states include pending, downloading, paused, failure, done and wait-for-Wi-Fi. The manager exposes add/list/pause/resume/pause-all/resume-all/delete/retry/rename operations.
- Normal active-task concurrency defaults to two. A remote setting is clamped to one through six.
- Direct-file downloads use multiple byte-range parts when the server supports stable range requests. The model tracks per-part progress, downloaded bytes, expected size, resume offsets and validators. Unsupported ranges or inconsistent file sizes can reset the task rather than append incompatible bytes.
- Failed downloads have an automatic retry path with refresh identifiers and bounded retry behaviour; Wi-Fi-only mode can pause tasks.
- VideoTask models separate video/audio paths, audio/video sizes, subtitle paths, merge state, SABR method and M3U8 state.
- CombinTask uses VidMate's native VidmateCodec library for audio/video muxing, M3U8 merging and audio conversion (including M4A/video-to-MP3 operations).
- The APK also contains a BitTorrent implementation, which is a separate feature and not required for Mobster's mainstream media extraction.

## Player architecture (verified at a high level)

- NewPlayerActivity hosts online/local player UI and can open completed downloads or URL/stream routes.
- A separate MainPlayer Android service owns a persistent player/session lifecycle and is bound through a local binder.
- The player tree includes ExoPlayer-derived code, local media playlists and YouTube/SABR-specific data-source implementations.
- Download-time M4V/M4A combination and media playback are separate code paths; VidmateCodec is not necessarily used to decode every playback stream.
- Some YouTube paths use custom SABR handling. This is not a generic extraction mechanism for all websites.

## Mobster comparison (based on current feature branch)

| Capability | VidMate 6.0302 evidence | Mobster current implementation |
|---|---|---|
| In-app browser | App-owned WebView, page scripts/bridge, request interception, download listener, referrer/user-agent context | WebView detection now carries an allowlisted User-Agent, Referer, Origin, Accept and Accept-Language context into analyzer, player and queued downloads; cookies/auth are explicitly excluded |
| Extractor | Separate service-client/data-source boundary and extractor runtime, partly dynamically loaded and backed by native app services | Bundled yt-dlp Python bridge; site support depends on yt-dlp and public access |
| Format UI | Multiple variants and multi-selection; separate playlist client | Single-video quality picker remains; playlist items are analyzed individually and each receives its own default quality ID |
| Playlist | Dedicated playlist extraction/selection path | Common YouTube list, /playlist, SoundCloud /sets and /albums URLs are inspected; up to 30 flat entries are selectable, then each selected item is analyzed before queueing |
| Queue | Persistent task state, explicit manager API, retry/Wi-Fi handling, concurrent tasks | WorkManager jobs with foreground notifications, pause/resume and retry; playlist selection enqueues separate jobs; safe request-context files now survive pause/resume |
| Segmentation | Parallel range-part model with resume offsets and validators | Three-part byte-range fallback only for ordinary direct files; yt-dlp handles other formats/fragments |
| Audio/video | Separate audio/video task files and native merge/conversion operations | yt-dlp combined/separate format selection and FFmpegKit stream-copy merge |
| Subtitles | Subtitle file/path/state represented in download task | Native player exposes VTT, SRT, TTML and ASS/SSA tracks when the extractor provides public subtitle URLs; persistent subtitle sidecar downloads are still missing |
| Playback | Separate online/local player flows, persistent player service and YouTube/SABR paths | Media3 player with yt-dlp-resolved streams; YouTube iframe player fallback; no verified device parity |

This comparison is source-code architecture analysis, not a claim that every VidMate feature was exercised at runtime. The browser-context handoff uses a deliberately limited header allowlist. Session cookies are handled separately through encrypted local storage; authorization and proxy credentials are not forwarded. Playlist selection is implemented for common URL patterns, but remains a bounded best-effort flow: it is not a replica of VidMate's dedicated extractor service or remote playlist backend, and individual items can still fail independently. The download options sheet now supports selecting multiple extracted formats and queues each as an independent WorkManager job, preserving a separate job directory and request context for each selected format. WorkManager progress and terminal results now retain the allowlisted request-context file reference; the Downloads screen and notification actions use one shared work identity, and manual retry/resume preserves the original Referer/User-Agent context. Terminal failures retain that context for a user retry, while successful completion and cancellation clean it up. Playlist queueing now honors the user's configured default quality (including audio-only and target-resolution selection) instead of always choosing the extractor's best default. The native player also maps ASS/SSA subtitle tracks into Media3 and labels tracks using extractor-provided language/name metadata; subtitle URLs are accepted over HTTP or HTTPS. These remain incremental interoperability improvements: Mobster still does not provide per-playlist-item manual multi-format selection or a full replica of VidMate's native task manager. Remaining large gaps include VidMate's separate extractor/service backend, true multi-format selection across all playlist items, SABR-specific playback, native codec parity, and exhaustive device-tested platform support.



## Mobster implementation changes informed by this analysis

The Mobster feature branch now includes these changes (CI verification is running for the newest commits; device-level validation remains outstanding):

1. **Browser request context** — BrowserActivity captures an allowlist of User-Agent, Referer, Origin, Accept, Accept-Language and Cookie for app-owned WebView requests. Cookies are separated from ordinary headers and encrypted at rest with an Android Keystore AES-GCM key before being attached to a queued download; Authorization, proxy credentials and arbitrary headers are excluded.
2. **Safe propagation** — The filtered JSON context is carried into SearchActivity, yt-dlp analysis, feed/player resolution and DownloadOptionsSheet. The same context is persisted beside the WorkManager job and supplied to the background downloader.
3. **Credential handling** — Cookies may be forwarded only from Mobster's own WebView for the corresponding media request; queued cookies are encrypted at rest and decrypted inside the worker. Authorization, proxy credentials and arbitrary headers are excluded. Ordinary header values are allowlisted and sanitized.
4. **Pause/resume correctness** — The worker no longer deletes the persisted request-context file when it returns a paused state. Resume can therefore retry the same protected-by-origin public media URL with its original non-sensitive request context.
5. **Playlist selection** — A bounded flat extractor returns at most 30 playlist entries for common playlist/album URL patterns. The user can select/deselect items; Mobster analyzes each selected item concurrently (maximum three at once), applies the configured default quality where available, and enqueues separate WorkManager jobs. Failed entries remain selected so they can be retried.

These are independently implemented interoperability improvements, not copied VidMate code. CI success will prove compilation/package integrity only; on-device browser extraction, playback, pause/resume and playlist smoke tests are still required.

## Host capabilities visible from manifest

The host declares storage, network, notification, wake-lock, overlay, package-install and foreground-service related permissions. This is a component/permission inventory only; a manifest permission does not prove that a particular feature works or is used during every session.

## Toolchain and reproducibility

- JADX 1.5.7 (release archive SHA-256 checked)
- Apktool 3.0.3 (JAR SHA-256 checked)
- APK integrity verified before decompilation.
- GitHub Actions analysis run: [44631826715](https://github.com/inzyhere/UniversalVideoExtractor/actions/runs/44631826715)

## Next analysis tasks

1. Finish Smali cross-checks for obfuscated extractor and player call paths; JADX output has known decompilation errors.
2. Trace the plugin's browser-to-extractor request lifecycle, including page scripts, service calls and playlist/format response models.
3. Compare download-task persistence, retry, segmented range recovery, merge and subtitle flows against Mobster's WorkManager implementation.
4. Build a unified download queue/history surface with per-task progress, retry, pause/resume, cancellation and recovery after process death.
5. Expand format selection to playlist-wide per-item quality choices and improve size/container compatibility reporting.
6. Trace player session, subtitle and audio/video data-source paths; add independent equivalents where public formats permit.
7. Run focused Python/Kotlin tests and Android CI, then perform real-device smoke tests for browser capture, extraction, downloads, merge, pause/resume and playback.

This is interoperability-oriented analysis of application behaviour and architecture. It does not reproduce proprietary source in Mobster or attempt to decrypt DRM-protected streams.
