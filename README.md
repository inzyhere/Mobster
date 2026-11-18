# Universal Video Extractor

An Android app using Kotlin, Jetpack Compose, Chaquopy, and yt-dlp.

## Current MVP

- Paste a video URL and analyze it with yt-dlp.
- List formats which already contain both audio and video.
- Download the selected combined format.
- Copy the result into **Downloads/UniversalVideoExtractor** on Android 10+.

This first version deliberately does not merge separate video and audio streams. That requires an FFmpeg integration, which is a planned follow-up. Site support depends on yt-dlp and individual site restrictions. It does not bypass DRM, paywalls, or access controls. Only download media you own or are authorized to save.

## Build an APK in GitHub

Every push to `main` starts the **Build Android APK** workflow. You can also run it manually:

1. Open the repository's **Actions** tab.
2. Select **Build Android APK**.
3. Tap **Run workflow** and confirm.
4. When the run succeeds, open it and download the `UniversalVideoExtractor-debug` artifact.
5. Extract the ZIP; install `app-debug.apk` on your Android device.

The APK is a debug-signed test build, not a Play Store release.

## Technical stack

- Kotlin + Jetpack Compose
- Chaquopy 17.2.0 with Python 3.11
- yt-dlp 2026.10.26
- GitHub Actions for cloud builds
