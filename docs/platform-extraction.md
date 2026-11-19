# Mobster platform extraction strategy

Last reviewed: 2026-11-19

## Design

Mobster separates these input paths:

1. **Source detection** — identify the foreground app and a visible/shared media-page URL.
2. **Platform extraction** — pass the URL to the bundled yt-dlp engine. yt-dlp selects the matching site extractor; Mobster records a platform profile for diagnostics.
3. **Media-session URI capture** — read the current media URI only when another app voluntarily publishes it through Android's playback-session metadata and the user enables notification access.
4. **User-shared file import** — when another app explicitly shares a local media `content://` URI, copy it into Mobster's private cache and publish it to Downloads using WorkManager.

The platform registry does not inspect another app's private player state, app database, cookies, or decrypted network traffic. Media-session capture reads only the `METADATA_KEY_MEDIA_URI` field that the source app chooses to publish; it is not a private-player inspection API.

## Platform capability tiers

| Platform | URL route | Current capability |
|---|---|---|---|
| Firefox for Android | Mobster Media Bridge WebExtension | Observes active HTML video/resource timing; requires add-on installation and a user tap to hand off a candidate |
| Cross-app media session | Notification Access + `METADATA_KEY_MEDIA_URI` | Optional; only when the source app publishes an HTTP(S) URI |
| YouTube / Shorts | yt-dlp YouTube extractor | Native extractor |
| Instagram / Reels / Stories / posts | yt-dlp Instagram extractors | Native extractor; per-link access may vary |
| Facebook videos / Reels | yt-dlp Facebook extractors | Native extractor; per-link access may vary |
| TikTok | yt-dlp TikTok extractor | Native extractor |
| X / Twitter | yt-dlp Twitter extractor | Native extractor |
| Reddit | yt-dlp Reddit extractor | Native extractor |
| Twitch | yt-dlp Twitch extractors | Native extractor |
| Vimeo | yt-dlp Vimeo extractor | Native extractor |
| Dailymotion | yt-dlp Dailymotion extractor | Native extractor |
| Pinterest | yt-dlp Pinterest extractor | Native extractor |
| Bilibili | yt-dlp Bilibili extractors | Native extractor |
| Bluesky | yt-dlp Bluesky extractor | Native extractor |
| VK | yt-dlp VK extractor | Native extractor |
| Rumble | yt-dlp Rumble extractor | Native extractor |
| Kick | yt-dlp Kick extractors | Native extractor |
| Snapchat Spotlight | yt-dlp SnapchatSpotlight extractor | Native extractor for public Spotlight URLs; not all Stories/Discover content |
| Snapchat app-local media | Android Share to Mobster | Import only when the user explicitly shares a media file |
| WhatsApp chat media | Android Share to Mobster | Import only when the user explicitly shares a media file |
| WhatsApp links | Resolve the original destination URL | Extract according to the destination platform |
| Other websites | yt-dlp generic extractor | Best-effort fallback; not guaranteed |

A listed yt-dlp extractor is not a guarantee that every URL works. Sites change, and access can depend on region, login, rate limits, or the particular media item. The supported-sites list itself recommends testing the exact URL.

## Firefox for Android browser extension

The companion add-on lives in `browser-extension/firefox`. It uses a Manifest V2 WebExtension because Mozilla's Android WebExtensions implementation has a different API/support profile from desktop Firefox. It observes actual HTML video playback and selected media URLs exposed through the page's Resource Timing API. When playback is active, it displays a small in-page Mobster action; tapping it opens the Android handoff. The toolbar popup remains available as a fallback. On detection it stores the candidate locally in extension storage. It does not send cookies or credentials to Mobster and never starts a download automatically. The user taps the extension action and then **Analyze in Mobster** to hand off the page URL and optional media URL using the `mobster://capture` deep link.

The XPI produced by CI is an unsigned testing artifact, not an AMO-published release. A public Firefox distribution requires testing on Firefox for Android and Mozilla Add-ons signing/review. Chrome for Android does not support extensions; other Android browsers must be tested individually before being called supported.

A media URL exposed by page resource timing may be a short-lived request URL, an incomplete segment, or a manifest that requires browser-specific headers. yt-dlp still has to validate the handoff. DRM-protected media remains unsupported.

## Android media-session source

Mobster can optionally be granted Android Notification Access and observe media-style notifications. When a notification carries a MediaSession token, Mobster reads the session's playback state and `MediaMetadata.METADATA_KEY_MEDIA_URI`. A URI is submitted to the existing candidate pipeline only while the session reports PLAYING, BUFFERING or CONNECTING. The extractor must still validate that URI and return downloadable formats before the floating action is shown.

This path can discover a URI only when the source app intentionally publishes one. Media sessions often publish title, artist and artwork but omit a raw stream URI. A published URI may also be a page URL rather than a final media stream. Therefore this is an additional signal, not a universal cross-app URL API. Mobster does not copy notification text, cookies or other notification contents.

## Chromium and browser sources

Known Chromium-family Android package profiles include Chrome, Samsung Internet, Brave, Edge, Opera, Opera GX, Vivaldi, Kiwi, Yandex, Cromite, Chromium, Bromite, Ecosia, DuckDuckGo, UC Browser, Cốc Cốc, Phoenix, Via, Aloha, ABP Browser, Lemur, Mises, Soul, 1DM Browser, Fulguris and Iron.

Firefox packages are recognized separately as non-Chromium browsers.

For external browsers, Mobster can use the Accessibility Service to read URLs/text actually exposed in the visible accessibility tree. It cannot inject JavaScript into another browser's private tabs or inspect its internal DOM. The DOM/resource scan is not available inside other browsers. The Firefox extension is the separate supported browser integration described above.

The package list is an explicit allowlist for source attribution and per-UID traffic monitoring. Unknown browsers may still surface visible URLs through accessibility. Package-name heuristics can recognize additional browser builds, but this is best-effort rather than a guarantee for every browser fork.

## Android sharing path

For WhatsApp, Snapchat and other apps that share a local video/audio/image through Android's standard share sheet:

- The user chooses **Share > Mobster**.
- Mobster consumes the granted URI permission while its Activity is open.
- Mobster copies the file into its own cache on an IO dispatcher.
- A WorkManager task publishes it under `Downloads/Mobster`.

This does not grant Mobster access to the sender app's private folders or all of its messages/statuses. If an app does not expose a shareable URI or public URL, Mobster cannot extract that private media.

## Authentication and protected media

- Cookies from Chrome, Instagram, YouTube or other apps are not copied into Mobster.
- Mobster does not import cookies, user-agent state, or authorization headers from Firefox, Chrome, Instagram, YouTube, or other external apps.
- The current extractor screen analyzes URLs supplied by the user or handed off from Firefox. Session-gated sites may still reject extraction because the browser's authenticated session is not transferred.
- DRM-protected media is not decrypted or downloaded.
- HTTPS traffic counters are correlation signals, not URL extractors.
- Android's `VpnService` can capture routed packets only after the user approves a VPN connection. It does not automatically decrypt HTTPS.
- PCAPdroid has a third-party control API and UDP packet-export mode, but it must be installed separately and the user must consent to capture. Its own documentation notes that many apps reject TLS inspection, QUIC decryption is unsupported, and root helps with many trust-store cases.
- No certificate interception or app-private data scraping is currently implemented in Mobster. DRM circumvention is out of scope.

## Maintenance strategy

- Keep the stable yt-dlp release pinned for reproducible production builds.
- Recheck the official supported-sites list and release notes before changing the pin.
- Add public, permission-safe smoke-test URLs for each platform to CI where the source permits stable fixtures.
- Record the actual yt-dlp `extractor_key`, platform profile, and classified error state in diagnostics.
- Promote an extractor from generic fallback to native only after an exact URL test succeeds on the bundled Android build.

## Research references

- yt-dlp supported sites: https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md
- yt-dlp release channel guidance: https://github.com/yt-dlp/yt-dlp#update
- Firefox for Android WebExtensions: https://extensionworkshop.allizom.org/documentation/develop/developing-extensions-for-firefox-for-android/
- Mozilla WebExtension manifest reference: https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/manifest.json
- Chrome Android extension availability: https://support.google.com/chrome_webstore/answer/1698338
- Android MediaSessionManager: https://developer.android.com/reference/android/media/session/MediaSessionManager
- Android MediaMetadata media URI: https://developer.android.com/reference/android/media/MediaMetadata#METADATA_KEY_MEDIA_URI
- PCAPdroid app integration API: https://github.com/emanuele-f/PCAPdroid/blob/master/docs/app_api.md
- PCAPdroid TLS decryption limitations: https://emanuele-f.github.io/PCAPdroid/tls_decryption.html


## Android 16 / Google Play release checks

The app target SDK is set to API 36 for new-app and update submission requirements effective 31 August 2026. This is a target-level migration, not proof of Play compliance. Long-running downloads still need device tests under Android 16 job quotas; the current queue uses WorkManager long-running workers and should be evaluated against user-initiated data transfer jobs for user-started downloads.

Sources:
- Google Play target API requirements: https://support.google.com/googleplay/android-developer/answer/11926878
- WorkManager long-running workers and Android 16 quotas: https://developer.android.com/develop/background-work/background-tasks/persistent/how-to/long-running


## Store-policy review

Google Play prohibits apps that infringe copyright or encourage/induce users to download copyrighted works without authorization. Before store submission, keep the user-facing positioning focused on media the user owns or is authorized to save, remove marketing examples that imply unauthorized platform downloads, and obtain legal review for each source integration. A disclaimer alone does not override the policy.

Source: https://support.google.com/googleplay/android-developer/answer/18265346
