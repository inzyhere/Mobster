# Vidzap

**Vidzap** is an Android media downloader built with Kotlin, Jetpack Compose, Python, and yt-dlp. It combines URL-based extraction, a built-in browser, Android share/clipboard entry points, and a best-effort accessibility-based media detection service.

> **Project status:** Active development. This is a debug/test build, not a production release. Detection and downloads are not universal; support depends on what Android exposes, the source website, yt-dlp, and the media's access requirements.

## Features

- **URL extraction:** Analyze supported page or media URLs with the bundled yt-dlp engine.
- **Format selection:** Inspect available formats before starting a download.
- **Built-in browser:** Open pages inside Vidzap and request media analysis from the browser toolbar.
- **Background downloads:** Queue supported downloads through AndroidX WorkManager.
- **Media detection (best effort):** Accessibility-based observation plus an optional Android media-session listener. The latter can receive a media URI only when the source app publishes one in its playback metadata. A floating download bubble is shown only after Vidzap identifies usable formats.
- **Clipboard and sharing:** Detect copied links and accept media or links explicitly shared to Vidzap through Android.
- **Shared-file import:** Import a local media file when another app explicitly shares an accessible Android `content://` URI.
- **Media processing:** FFmpegKit is included for supported media-processing operations.
- **Storage:** Save completed downloads to Android's Downloads area.

## Platform detection: what to expect

Vidzap has several separate input paths. They should not be confused with unrestricted access to other apps:

| Source | Current approach | Important limitation |
|---|---|---|
| Vidzap built-in browser | WebView URL and visible media/resource inspection; yt-dlp analysis | Some sites use blob/MSE streams, short-lived URLs, or app-scoped authentication that cannot be handed to yt-dlp as a normal URL |
| Chrome and other external browsers | Android Accessibility Service reads URL/text exposed in the visible accessibility tree | It cannot inspect a browser's private DOM, hidden requests, or internal tab data |
| Instagram, Facebook, YouTube and other apps | Accessibility-visible URLs plus optional Android media-session metadata URI | Most apps do not publish their private stream URL in session metadata; a visible player is not enough |
| Clipboard | Analyze a copied URL | Requires a usable URL; copying does not grant access to app-private media |
| Android Share sheet | Resolve a shared URL or import a shared local media URI | Only content the source app explicitly shares is available |

### Accessibility service

For background observation of visible content in other apps, Android requires the user to enable Vidzap's Accessibility Service in system settings. Android may also require the user to allow restricted settings for a sideloaded app on newer Android versions. Vidzap cannot silently enable this system permission.

The service can read only information that the source app exposes through Android's accessibility framework. The optional notification listener can read the URI in a media session only when the source app publishes it. Neither service provides access to hidden HTTPS requests, private app databases, private player state, or decrypted network traffic.

### Platform extractors

Vidzap delegates supported public URLs to yt-dlp. The bundled extractor includes platform-specific extractors for services such as YouTube, Instagram, Facebook, TikTok, X/Twitter, Reddit, Twitch, Vimeo, Snapchat Spotlight, and others. This is extractor availability, **not a promise that every link on those platforms will work**. Login requirements, region restrictions, rate limits, site changes, and individual media settings can prevent extraction.

The implementation notes and current platform capability table are in [docs/platform-extraction.md](docs/platform-extraction.md).

## Known limitations and security boundaries

- **No universal media detection:** Android app sandboxing prevents one app from freely inspecting another app's internal state.
- **No universal private URL extraction:** Android does not expose another app's private player URL to an ordinary third-party app. Per-UID traffic counters can correlate activity but do not reveal full HTTPS URLs or media payloads. Media-session metadata helps only when the source app publishes a URI.
- **No TLS interception:** Mobster does not currently install a certificate or perform man-in-the-middle interception. PCAPdroid is a possible opt-in companion for traffic diagnostics, but its TLS inspection is limited by certificate trust, certificate pinning, app-specific protocols and unsupported QUIC traffic.
- **No DRM circumvention:** DRM-protected, encrypted, private, paywalled, or otherwise access-controlled media is not decrypted or downloaded.
- **No cross-app cookie theft:** Cookies and login sessions from Chrome, YouTube, Instagram, or other apps are not copied into Vidzap. Signing in within Vidzap's own browser is separate and site-dependent.
- **No private-folder scraping:** Vidzap cannot read another app's private WhatsApp, Snapchat, Instagram, or other app storage. Use Android's Share action when the source app exposes a file.
- **Blob and segmented streams:** Some web players use `blob:` URLs, Media Source Extensions, HLS/DASH manifests, or short-lived segment requests. These may not be usable as a standalone yt-dlp input.
- **Browser session forwarding:** When analysing or downloading from Vidzap's own browser, Vidzap can pass that page's own cookies, user-agent, and referer to yt-dlp. This may help with sites that permit extraction using the browser session, but it does not bypass anti-bot checks or DRM. Cookies from Chrome or other apps are never imported.
- **Format and merge support varies:** Some sources provide separate audio/video streams. Successful selection, download, and merging depend on the available formats and the current implementation.
- **Background work is OS-managed:** Android may defer or stop background work under battery and system restrictions. A queued task is not the same as a completed download.
- **Architecture:** Current APK builds target ARM64-v8a only.

Download only content you own or have permission to save, and follow the source platform's terms and applicable laws.

## Compatibility

| Item | Current configuration |
|---|---|
| Platform | Android |
| Minimum Android version | Android 10 (API 29) |
| Target SDK | 35 |
| App version | 0.5.1 (version code 6) |
| ABI | ARM64-v8a |
| Python runtime | Python 3.11 via Chaquopy |
| Extractor | yt-dlp 2026.10.26 |

## Build a test APK

GitHub Actions builds a debug APK on pushes and pull requests targeting `main`, and can also be started manually.

1. Open the repository's **Actions** tab.
2. Select **Build Android APK**.
3. Choose **Run workflow** if you want to start a build manually.
4. Wait for the run to finish successfully.
5. Open the run and download the **`Vidzap-arm64-debug`** artifact.
6. Extract the ZIP and install `app-debug.apk` on a compatible ARM64 Android device.

The APK is **debug-signed** and intended for testing. It is not a production/Play Store release and does not yet use a dedicated persistent release signing key. Artifacts are retained by GitHub Actions for 14 days. A failed workflow does not produce a usable APK.

Latest build status: [Build Android APK workflow](https://github.com/inzyhere/UniversalVideoExtractor/actions/workflows/android.yml).

## Technology

- Kotlin
- Jetpack Compose and Material 3
- AndroidX WorkManager
- Kotlin Coroutines
- Chaquopy with Python 3.11
- yt-dlp
- FFmpegKit maintained distribution
- Android WebView
- GitHub Actions

## Third-party notices

Third-party license and notice files are maintained under `app/src/main/assets/licenses/`, including notices for FFmpegKit and QuickJS. Review those notices and the applicable upstream licenses before redistributing builds.

## Reporting a bug

A useful report includes:

- Site or app name and the public page URL (remove private tokens and query parameters first).
- Vidzap app version and Android version.
- Whether the issue happened in Vidzap's built-in browser, an external app, clipboard detection, or Android Share.
- The exact action taken and the error text or screenshot.
- Whether the Accessibility Service is enabled, if the issue concerns external-app detection.

Never share passwords, session cookies, authorization headers, private media URLs, or account credentials in an issue.

## Development

The Android app is built with Gradle. The CI workflow is at [`.github/workflows/android.yml`](.github/workflows/android.yml). The platform extraction design is documented in [`docs/platform-extraction.md`](docs/platform-extraction.md).
