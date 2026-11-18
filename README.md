# Vidzap

A lightweight Android video downloader built with Kotlin, Jetpack Compose, Python, and yt-dlp.

> **Project status:** Early development / test builds. Site compatibility and download reliability vary by source website, yt-dlp extractor support, and the media formats a site exposes. Not every URL is guaranteed to work.

## What it does

- Analyze supported media URLs with yt-dlp.
- Inspect available media formats before downloading.
- Download supported video formats through the app's download pipeline.
- Use FFmpegKit for media-processing capabilities where supported by the current implementation.
- Save downloaded files to Android storage.
- Provide a native Android interface built with Jetpack Compose.

Some sites expose separate video and audio streams rather than a combined file. Successful handling depends on the extractor, available formats, and the current app implementation; do not assume every source can be merged successfully.

## Compatibility

- **Platform:** Android
- **Minimum Android version:** Android 10 (API 29)
- **Current app version:** 0.5.1 (version code 6)
- **Build ABI:** ARM64-v8a
- **Python runtime:** Python 3.11 via Chaquopy
- **Extractor:** yt-dlp 2026.10.26

The current build is configured for ARM64 devices only. Other CPU architectures are not included in the APK.

## Build and install a test APK

GitHub Actions builds the Android debug APK when changes are pushed to `main`. You can also start a build manually:

1. Open the repository's **Actions** tab.
2. Select **Build Android APK**.
3. Choose **Run workflow** and confirm.
4. Wait for the workflow to finish successfully.
5. Open the successful run and download the `UniversalVideoExtractor-debug` artifact.
6. Extract the ZIP archive and install `app-debug.apk` on a compatible Android device.

The generated APK is a **debug-signed test build**, not a production or Play Store release. A failed workflow does not produce a usable APK artifact.

## Technology

- Kotlin
- Jetpack Compose + Material 3
- AndroidX WorkManager and Kotlin Coroutines
- Chaquopy with Python 3.11
- yt-dlp
- FFmpegKit maintained distribution
- GitHub Actions

## Third-party notices

This project includes third-party components. License and notice files are kept in `app/src/main/assets/licenses/`, including notices for FFmpegKit and QuickJS. Review those files and the applicable upstream licenses before redistributing builds.

## Limitations and responsible use

- Website support depends on yt-dlp and each site's current implementation; websites can change without notice.
- Private, DRM-protected, paywalled, or otherwise access-controlled content is not supported for circumvention.
- The app does not guarantee that every URL, resolution, codec, or audio/video combination can be downloaded.
- Download only content you own or have permission to save, and follow the relevant website terms and applicable laws.

## Development

The Android project is built with Gradle. The CI workflow is located at `.github/workflows/android.yml`.

Issues and reproducible bug reports are welcome. When reporting a failed URL, include the site domain, Android version, app version, and the relevant error text. Avoid sharing private URLs, cookies, account credentials, or other sensitive information.
