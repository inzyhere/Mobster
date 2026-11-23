# Mobster

**Mobster** is a media discovery and social platform with an Android client, built around a shared backend/API intended to support Android, web and iOS. Its current Android app combines public-media discovery, playback and downloads (Kotlin, Jetpack Compose, Python and yt-dlp) with the evolving Mobster community layer: profiles, follows, text/audio posts, notifications and moderation. URL-based extraction, Android share/clipboard entry points, an optional Firefox for Android WebExtension bridge, and opt-in accessibility/media-session signals support the downloader experience.

> **Project status:** Active development. This is a debug/test build, not a production release. Detection and downloads are not universal; support depends on what Android exposes, the source website, yt-dlp, and the media's access requirements.

## Architecture roadmap

- Future advertising and creator-platform capabilities are intentionally deferred. Their separation boundaries and privacy/financial design constraints are recorded in [`docs/MOBSTER_PLATFORM_EXTENSIBILITY.md`](docs/MOBSTER_PLATFORM_EXTENSIBILITY.md); no ads, billing or creator monetization are currently implemented.

## Features

- **Home discovery:** public/indexed video discovery with cross-platform source labels, cached-feed fallback, and pagination.
- **Cross-platform search:** search fans out to YouTube, Facebook, Instagram, TikTok, Vimeo, Dailymotion, Reddit, X, Rumble and Twitch public/indexed video results; the All tab can also include SoundCloud. Search status reports per-platform result counts and provider failures rather than silently implying every source responded.
- **Search defaults and browser routing:** opening discovery search with no query automatically runs `popular videos`. Ordinary website addresses and profile/pages open in Mobster's built-in browser; recognized video/playlist URLs open the analyzer; plain keywords such as `instagram` stay in cross-platform discovery search.
- **Home playback and downloads:** direct Play action plus an in-place download-options sheet, so choosing a format does not take the user away from the feed.
- **URL extraction:** Analyze supported page or media URLs with the bundled yt-dlp engine.
- **Format selection:** Inspect available formats before starting a download.
- **Large playlists:** Inspect public playlist entries in pages of up to 30, keep selection across pages, and queue the selected items as separate durable download tasks.
- **Firefox Android extension:** The companion WebExtension observes active HTML video playback and eligible media-resource URLs in the current tab. The user explicitly taps the extension to send the page/stream candidate to Mobster for analysis.
- **Background downloads:** Queue supported downloads through AndroidX WorkManager.
- **Scheduled downloads:** Start immediately, use the quick 1-hour/6-hour presets, or select an exact local date and time. The same scheduler is exposed from the feed/player download sheet, the URL analyzer, playlist batches, and Shorts. Android may defer execution for battery or network constraints; the selected time is not an exact-alarm guarantee.
- **Download queue controls:** Review queued/running/completed/failed work, pause, resume, retry, cancel individual or all jobs, and see stored schedule and progress metadata across Activity/app restarts.
- **Resumable multi-connection downloads:** For direct media servers that support stable byte ranges and validators, Mobster downloads in 2–4 parallel ranges, retries interrupted segments, persists partial chunks, and assembles the completed file. Unsupported range servers fall back to yt-dlp's normal transfer path.
- **Adaptive streams and format conversion:** yt-dlp handles supported HLS/DASH/fragmented sources; separate audio/video tracks can be downloaded concurrently and merged with FFmpeg. Audio-only output can be converted to MP3, M4A, FLAC, WAV, or OGG where the source and FFmpeg codecs allow it.
- **Wi-Fi-only downloads:** Optionally hold queued downloads until Android reports an active Wi-Fi transport (metered Wi-Fi is accepted; mobile data is not). Changing the preference refreshes eligible WorkManager requests and pending Android 14+ torrent-job network requirements.
- **BitTorrent:** Add magnet links or `.torrent` files, monitor peer/seed connections and transfer progress, pause/resume tasks, and optionally download sequentially for media preview.
- **Media detection (best effort):** Accessibility-based observation plus an optional Android media-session listener. The latter can receive a media URI only when the source app publishes one in its playback metadata. A floating download bubble is shown only after Mobster identifies usable formats.
- **Clipboard and sharing:** Detect copied links and accept media or links explicitly shared to Mobster through Android.
- **Shared-file import:** Import a local media file when another app explicitly shares an accessible Android `content://` URI.
- **Media processing:** FFmpegKit is included for supported media-processing operations.
- **Storage:** Save completed downloads to Android's Downloads area.

## Platform detection: what to expect

Mobster has several separate input paths. They should not be confused with unrestricted access to other apps:

| Source | Current approach | Important limitation |
|---|---|---|
| Firefox for Android with Mobster Media Bridge | WebExtension observes an active HTML video and eligible Resource Timing URLs; the user taps the add-on to hand off the URL | Requires installing the companion add-on; browser cookies are not exported; DRM streams are not downloaded |
| Chrome for Android | Chrome **Share → Mobster**, or Android **Open with Mobster** for a web link | Explicit user handoff; Chrome mobile does not support extensions or expose its hidden request list |
| YouTube, Instagram, Facebook, TikTok, X, Reddit and other supported platforms | **Share → Mobster** sends the public page URL to the bundled yt-dlp extractor | Public/reachable links only; each media item can still fail because of privacy, login, rate limits, DRM or site changes |
| WhatsApp, Snapchat, Telegram and other apps sharing local media | **Share → Mobster** imports the shared video/audio/image URI | Only the file the source app explicitly shares; no private chats, statuses or storage access |
| Other external browsers | Android Share/Open with handoff; Firefox can additionally use the Mobster extension | Accessibility can read only URLs/text exposed in the visible accessibility tree; it cannot inspect private DOM or hidden requests |
| Clipboard | Analyze a copied URL | Requires a usable URL; copying does not grant access to app-private media |

### Firefox Android extension

The companion add-on is in `browser-extension/firefox`. It uses Firefox WebExtension APIs to observe active HTML video playback and eligible media URLs exposed by the page's Resource Timing API. It does not inspect Firefox's private network stack, export cookies, or start a download automatically. The user explicitly taps **Analyze in Mobster** to send the page and optional media URL through the `mobster://capture` handoff.

The CI workflow packages an XPI for validation and distribution testing. It is not yet Mozilla-AMO signed or published. Before a public release, the extension must pass Firefox for Android device testing and Mozilla Add-ons review/signing. Chrome for Android does not support browser extensions, so this add-on does not work in Chrome mobile.

### Chrome and social-app sharing

On Chrome for Android, open the page and use **⋮ → Share → Mobster**. The same Share target is available to other Android apps that publish their public post/video link through the system Sharesheet. Mobster opens its dedicated analyzer; it does not read Chrome's hidden network traffic or silently watch tabs.

For local media, use the source app's **Share → Mobster** action on the actual file. The receiving app imports only the URI granted by Android. App-private content that is not shared as a URL or file remains inaccessible.

### Accessibility service

For background observation of visible content in other apps, Android requires the user to enable Mobster's Accessibility Service in system settings. Mobster now shows an in-app disclosure and requires affirmative consent before enabling the service. Android may also require the user to allow restricted settings for a sideloaded app on newer Android versions.

The service can read only information that the source app exposes through Android's accessibility framework. The optional notification listener can read the URI in a media session only when the source app publishes it. Neither service provides access to hidden HTTPS requests, private app databases, private player state, or decrypted network traffic.

### Platform extractors

Mobster delegates supported public URLs to yt-dlp. The bundled extractor includes platform-specific extractors for services such as YouTube, Instagram, Facebook, TikTok, X/Twitter, Reddit, Twitch, Vimeo, Snapchat Spotlight, and others. This is extractor availability, **not a promise that every link on those platforms will work**. Login requirements, region restrictions, rate limits, site changes, and individual media settings can prevent extraction.

The implementation notes and current platform capability table are in [docs/platform-extraction.md](docs/platform-extraction.md).


## Discovery feed and Shorts (experimental)

The feature branch adds two discovery surfaces:

- **Home feed:** searches public, indexable video results across the configured search providers, interleaves and de-duplicates candidates, and supports topic searches, refresh, and page-based loading as the list approaches its end.
- **Shorts:** a vertical, mixed-source feed that filters for short-form URLs and videos up to three minutes where duration is known. It has its own pagination and an optional auto-advance setting.
- **Shorts downloads:** open the shared quality/format and schedule sheet from a Short, rather than silently selecting the first available format.
- **Loading states:** Home and Shorts show skeleton placeholders while the first batch is loading; later pages show an in-feed loading indicator.
- **One-tap playback:** tap a feed card's central Play icon (or thumbnail) to open the Mobster player and start resolving playback. Playback remains source-dependent; a search result is not proof that its stream is playable.
- **Inline download options:** tap a feed card's Download icon to open the quality/format selector as a bottom sheet over Home. Mobster analyzes the page in place, lets the user choose an available format, queues the download with WorkManager, and dismisses the sheet after queueing. The Home feed stays underneath; the feed download action no longer navigates to the separate analyzer Activity.
- **Back behavior:** Back from a non-Home tab returns to Home. Back while already on Home backgrounds the task instead of finishing the main Activity.
- **Local preference signals:** the app records feed impressions, swipe-away events, search terms, playback starts, native-player watch duration/completion, replay actions, likes, dislikes, saves, and "Not interested" actions. Creator and topic affinity are derived when those fields are available.
- **On-device ranking:** a small deterministic ranking baseline uses title-token matches, available creator/topic affinity, explicit feedback, novelty, freshness when supplied, and platform diversity. It is not a trained recommendation model and is not equivalent to YouTube, Instagram, or TikTok's ranking systems.

### Recommendation data and privacy

Feed engagement is stored locally in Mobster's app-private SharedPreferences, bounded to the most recent 1,000 events. When the user signs in, selected recommendation signals and Watch Later entries sync to their UID-scoped Firestore collections. Watch history is restored and merged across signed-in devices. The local profile remains available without an account; clearing app data removes the local copy.

Signals are best-effort, not complete analytics: watch duration and completion are measured for Mobster's native Media3 player; the embedded YouTube player does not expose equivalent reliable duration/completion callbacks to this implementation. Swipe-away is inferred from feed visibility/page changes, so it should not be interpreted as proof that a user disliked a video.

Discovery results depend on public search indexing and extractor availability. They are not direct access to each platform's personalized in-app feed, and search results may be repetitive, unavailable, region-dependent, or unsuitable for short-form playback.

## Known limitations and security boundaries

- **No universal media detection:** Android app sandboxing prevents one app from freely inspecting another app's internal state.
- **No universal private URL extraction:** Android does not expose another app's private player URL to an ordinary third-party app. Per-UID traffic counters can correlate activity but do not reveal full HTTPS URLs or media payloads. Media-session metadata helps only when the source app publishes a URI.
- **No TLS interception:** Mobster does not currently install a certificate or perform man-in-the-middle interception. PCAPdroid is a possible opt-in companion for traffic diagnostics, but its TLS inspection is limited by certificate trust, certificate pinning, app-specific protocols and unsupported QUIC traffic.
- **No DRM circumvention:** DRM-protected, encrypted, private, paywalled, or otherwise access-controlled media is not decrypted or downloaded.
- **No cross-app cookie theft:** Cookies and login sessions from Chrome, YouTube, Instagram, or other apps are not copied into Mobster. Signing in within Mobster's own browser is separate and site-dependent.
- **No private-folder scraping:** Mobster cannot read another app's private WhatsApp, Snapchat, Instagram, or other app storage. Use Android's Share action when the source app exposes a file.
- **Blob and segmented streams:** Some web players use `blob:` URLs, Media Source Extensions, HLS/DASH manifests, or short-lived segment requests. These may not be usable as a standalone yt-dlp input.
- **Format and merge support varies:** Some sources provide separate audio/video streams. Successful selection, download, and merging depend on the available formats and the current implementation.
- **Background work is OS-managed:** Android may defer or stop background work under battery and system restrictions. A queued task is not the same as a completed download.
- **Architecture:** Current APK builds target ARM64-v8a only.

Download only content you own or have permission to save, and follow the source platform's terms and applicable laws. Google Play prohibits apps that encourage or induce copyright infringement; marketing the app as a way to download other people's copyrighted platform content can make store approval unlikely without appropriate rights.

## Compatibility

| Item | Current configuration |
|---|---|
| Platform | Android |
| Minimum Android version | Android 10 (API 29) |
| Target SDK | 36 |
| App version | 0.6.0 (version code 7) |
| ABI | ARM64-v8a |
| Python runtime | Python 3.11 via Chaquopy |
| Extractor | yt-dlp 2026.10.26 |

## Build an Android review APK locally in Termux

The review APK is built on your Android device. This path does not use GitHub Actions runners or artifact storage and does not run backend, Python unit, browser-extension or emulator test suites.

1. Clone the repository into Termux's private home directory (not shared Android storage) and switch to `feature/mobster-discovery-feed`.
2. Make sure Java 17+, Gradle, Python 3.8–3.13, Android SDK Platform 37 and Android SDK Build Tools (including `apksigner`) are installed. Set `ANDROID_HOME` or `ANDROID_SDK_ROOT` to the SDK directory.
3. From the repository root, run:

   ```bash
   bash scripts/build-android-termux.sh
   ```

4. The script checks the toolchain, downloads the pinned ARM64 QuickJS runtime if it is absent, runs `:app:assembleDebug`, verifies the APK signature and copies the APK to Android's Download folder when Termux storage access is available.

Expected output: `app/build/outputs/apk/debug/app-debug.apk` and, when shared storage is accessible, `/storage/emulated/0/Download/Mobster-Android-Review-ARM64-debug.apk`.

The build is ARM64-only, debug-signed and intended for hands-on review on Android 10 (API 29) or newer. It is not a Play Store release. First-time builds need network access to resolve Gradle/Maven and Chaquopy dependencies. Keep the checkout and Gradle cache in Termux's private filesystem for better performance and fewer shared-storage permission issues.

If Google sign-in is tested, the SHA-1 printed by `apksigner` must be registered on the matching Firebase/Google Android OAuth client. Do not change the application ID to solve signing issues.

The separate full-validation workflow remains available for a later validation milestone; production Firebase deployment remains separately gated.
## Technology

- Kotlin
- Jetpack Compose and Material 3
- AndroidX WorkManager
- Kotlin Coroutines
- Chaquopy with Python 3.11
- yt-dlp
- FFmpegKit maintained distribution
- Firefox for Android WebExtensions (companion add-on)
- GitHub Actions

## Third-party notices

Third-party license and notice files are maintained under `app/src/main/assets/licenses/`, including notices for FFmpegKit and QuickJS. Review those notices and the applicable upstream licenses before redistributing builds.

## Reporting a bug

A useful report includes:

- Site or app name and the public page URL (remove private tokens and query parameters first).
- Mobster app version and Android version.
- Whether the issue happened in Firefox with the Mobster extension, another external app, clipboard detection, or Android Share.
- The exact action taken and the error text or screenshot.
- Whether the Accessibility Service is enabled, if the issue concerns external-app detection.

Never share passwords, session cookies, authorization headers, private media URLs, or account credentials in an issue.

## Development

The Android app is built with Gradle. The CI workflow is at [`.github/workflows/android.yml`](.github/workflows/android.yml). The platform extraction design is documented in [`docs/platform-extraction.md`](docs/platform-extraction.md).


## Playback and download controls

- **Resolved media player:** Mobster uses Media3/ExoPlayer with an in-app control layer for seeking, playback speed, direct mute/unmute and captions actions, fullscreen, available video/audio track selection, audio-only mode, picture-in-picture, and touch gestures for seeking, brightness, and volume. The video page shows the title and creator/platform identity when supplied by the source. Available controls depend on the source's exposed tracks and stream format.
- **YouTube playback:** YouTube URLs are routed to YouTube's official embedded IFrame player rather than relying on yt-dlp stream extraction for playback. Mobster's playback/pause and speed controls stay synchronized with the embedded player's state, alongside a Mobster fullscreen action and an **Open in YouTube** fallback; captions and mute remain available through YouTube's controls.
- **Wi-Fi-only enforcement:** The setting checks for a validated Wi-Fi transport, not merely an unmetered connection. It checks available network transports so a VPN over Wi-Fi does not falsely look like cellular-only service. A queued download waits/retries without validated Wi-Fi. Toggling the setting refreshes eligible queued downloads and pending Android 14+ torrent-job constraints; Android still controls background execution timing.
- **Torrent transfers:** The Downloads screen exposes magnet and torrent-file entry, sequential mode, peer/seed counts, progress, pause/resume, and task removal. Removing a task does not automatically delete its downloaded data.

## Watch history and native playback

- The app includes a local, on-device watch history with search, chronological day grouping, per-item removal, and clear-all controls. History is recorded when a Mobster player session is opened and stores the source URL, title, thumbnail, uploader, platform, and last-opened timestamp.
- The native Media3 player is used when the source extractor exposes a single stream containing both audio and video. Adaptive-only sources that expose separate tracks without a directly playable combined stream may not play in this implementation.
- YouTube stream extraction is best-effort and may stop working when YouTube changes its delivery/player implementation. It does not bypass DRM, sign-in restrictions, or other access controls. Users should only access or download content they are authorized to use.


## YouTube account connection and playlist management

The **Me** screen has a separate, optional YouTube authorization flow. It requests `youtube.readonly` for account data and `youtube.force-ssl` for the playlist mutations, only after the user chooses to connect YouTube. Those are the scopes accepted by the YouTube playlist insert/delete endpoints; Mobster avoids the broader `youtube` account-management scope. The official YouTube Data API integration reads the signed-in channel profile/statistics, paginated playlists and subscriptions, and liked videos through the channel's API-provided likes playlist. It also supports creating private playlists, opening playlists to browse their videos, adding a video by YouTube URL/ID, removing a playlist item, and deleting a playlist. Playlist mutations affect the user's actual YouTube account and require the broader management permission. This connection is separate from Firebase sign-in; the Mobster Google account does not automatically grant YouTube access.

The OAuth access token is held in app memory for the active session and is not persisted by Mobster. Disconnect revokes the requested YouTube permission. Mobster does not store the user's Google password or a client secret.

Before testing, the project owner must enable **YouTube Data API v3** in the Google Cloud project and configure an Android OAuth client for package `com.inzyhere.universalvideoextractor` with the correct app-signing SHA-1 fingerprint. Complete the OAuth consent-screen branding and provide the required privacy-policy and terms URLs. Google may require OAuth verification before the app can be distributed broadly. The requested YouTube scopes are sensitive; clearly disclose their purpose and request them only after the user intentionally connects YouTube.

The API does **not** expose a supported way to read or write a user's actual YouTube watch history, search history, playback progress, or Watch Later list. Mobster's own history and search events remain Mobster data; they are not represented as YouTube account history. Google Takeout can be considered separately for a user-initiated historical import, but it is not live synchronization. See the [YouTube authorization guide](https://developers.google.com/youtube/data/guides/authentication), [playlist API guide](https://developers.google.com/youtube/v3/guides/implementation/playlists), and [Android authorization guide](https://developer.android.com/identity/authorization).

## Firebase account and administrator setup

The Android app currently uses the Google Play Services sign-in account chooser to obtain a Google ID token for Firebase Authentication. This is distinct from a device passkey or biometric screen-lock prompt. Firestore rules must be deployed before account sync can work. User documents are scoped to the authenticated UID; client writes cannot assign the `admin`, `role`, or `isAdmin` fields.

The optional administrator bootstrap is a Firebase callable Cloud Function in `functions/index.js`. Its server-side allowlist is configured to `mr.inzyhere@gmail.com`. It grants the Firebase custom claim `admin: true` only when the caller has a verified Google email matching that address. No admin password or service-account key is stored in the APK or repository.

A trusted project maintainer must deploy the function with `firebase use mobster-cac5b` and `firebase deploy --only functions:claimMobsterAdmin`. The function source is included, but a repository commit does not deploy backend code to Firebase. Deployment may require Cloud Functions billing/plan setup. Never commit service-account private keys. After deployment, sign in to Mobster with the approved account and tap **Verify administrator access** in Me.
