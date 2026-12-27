<div align="center">

# Mobster

**Discover. Watch. Listen. Save.**

A native Android media app built around discovery, playback and your personal library.

Android 10+ · ARM64 · Source-available · In development

[Features](#features) · [Download](#download) · [Screenshots](#screenshots) · [Development](#development) · [Feedback](#feedback-and-contributions)

</div>

> **Development preview.** Mobster is being tested on Android. A signed public APK and current app screenshots will be added after real-device and provider-access verification. Some features and provider integrations are still experimental.

## Why Mobster?

Finding a video, switching to a player, saving it for later and organizing a collection often means juggling several apps. Mobster brings those everyday media workflows into one native Android experience.

The project is designed to give people more control over what they discover, how they play it and what they keep offline. Its longer-term vision is to help people connect through shared interests and creative work.

## Features

The following capabilities are implemented or under active development in the Android project. Availability depends on the build, media source, device and permissions.

- **Discover videos and music:** browse personalized feeds, explore short-form video and live content, and search supported media sources.
- **Watch and listen:** native video playback, floating mini-player controls, a dedicated music experience and playback queues. Playback uses the native player for supported sources. Sources that require an embedded player may remain unavailable.
- **Save for offline use:** select available audio or video formats and quality, manage background download queues and save supported playlists or individual media.
- **Pick up where you left off:** local history and saved playlists help you return to media without searching for it again.
- **Share links into Mobster:** open supported media from Android's share menu or use optional, permission-based link detection.
- **Make it yours:** guest access, account and profile features, personal recommendations and community interactions are part of the evolving experience.

**[Try Mobster Video Search](https://search.mobster.online/)** (web beta).
Guest results open on the publisher's site. Coverage is limited.
New searches may take time or return no matches. The [release and improvement
plan](docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md#release-policy) tracks
discovery, relevance and speed alongside stable releases.

The [guest web client](https://mobster.online/) is available. Passkeys,
the music experience, GIF comments and creator-owned storage continue
to be tested. The iOS client is planned.

## Download

**Public Android preview: pending device verification.**

| Requirement | Target |
| --- | --- |
| Platform | Android 10 (API 29) or newer |
| Architecture | ARM64-v8a |
| Distribution | Signed APK via GitHub Releases, once approved |

<!-- APK DOWNLOAD SLOT: replace this comment and the pending status with the direct, verified signed APK release link, version, SHA-256 checksum and installation notes after on-device testing. -->

Do not install an unsigned build or an APK from an unofficial mirror. A signed release and its verification details will be published together.

## Screenshots

Current light and dark mode screenshots will appear here after the Android preview has been tested. The gallery will show the actual app, including discovery, video and music playback, the library and profile.

<!-- SCREENSHOT GALLERY SLOT: add authentic, device-verified screenshots with descriptive alt text; use relative paths from docs/showcase/. -->

## Development

Mobster's Android client uses Kotlin, Jetpack Compose, Material 3 and Media3. The shared backend uses Python and PostgreSQL, and its experimental independent video discovery pipeline includes a Rust crawler and indexing components.

The current development branch is `feature/mobster-discovery-feed`.

```sh
git clone --branch feature/mobster-discovery-feed https://github.com/inzyhere/Mobster.git
cd Mobster
```

See the [Android build configuration](app/build.gradle.kts) and [local Firebase setup](docs/MOBSTER_LOCAL_FIREBASE_CONFIG.md) before building. Use your own development endpoints, credentials and signing configuration. Production credentials are not required for contribution or local development.

### Project documentation

- [Product vision](docs/MOBSTER_PRODUCT_VISION.md) and [media platform design](docs/MOBSTER_UNIVERSAL_MEDIA_PLATFORM.md)
- [Backend architecture](docs/backend-architecture.md) and [native authentication](docs/MOBSTER_NATIVE_AUTH.md)
- [Independent video search roadmap](docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md) and [search architecture](docs/MOBSTER_VIDEO_SEARCH_REPLACEMENT.md)
- [Music API](docs/MOBSTER_MUSIC_API.md) and [development tracker](docs/MOBSTER_COMPLETION_TRACKER.md)

## Feedback and contributions

Found a reproducible issue or have an improvement in mind? [Open an issue](https://github.com/inzyhere/Mobster/issues). Include your device, Android version, steps to reproduce and expected behavior. Never include account credentials or private media.

Design feedback, documentation suggestions and focused technical proposals are welcome. Please read the [contribution guide](CONTRIBUTING.md) and [CLA](CLA.md). Formal external code acceptance is gated until the maintainer establishes the private CLA assent process and opens intake.

Report security concerns privately through the process in [SECURITY.md](SECURITY.md).

## Responsible media access

Mobster is intended for supported public media and files you are permitted to access or save. It does not bypass DRM, paywalls or account access controls. Optional link detection requires user permission; provider availability and supported formats can change.

## License

Copyright © 2026 SHAIKH IJMAM SHAIKH MUKHTAR.

Mobster's original covered code is licensed under the [Mobster Development License v1.0](LICENSE), a source-available license, not an OSI-approved open-source license. Learning, local development and preparing contributions are permitted under its terms; commercial exploitation and independent distribution are reserved, subject to applicable law, GitHub's terms and separate permissions.

Third-party components retain their respective licenses. See the [third-party license audit](docs/THIRD_PARTY_LICENSE_AUDIT.md) before redistribution.

Maintained by [@inzyhere](https://github.com/inzyhere).
