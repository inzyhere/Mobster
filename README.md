<div align="center">

<img src="web/public/assets/logo.svg" width="88" height="88" alt="Mobster logo">

# Mobster

### Find something worth sharing.

Discover videos, get lost in a good playlist, share a moment with friends and find people who are into the same things.

<a href="https://github.com/inzyhere/Mobster/releases/download/v0.6.0-beta.20261229.52378902765/Mobster-owner-signed.apk"><img src="docs/showcase/download-beta.svg" width="248" height="52" alt="Download the signed Android beta APK"></a>

[![Beta](https://img.shields.io/badge/release-0.6.0%20beta-e60032?style=flat-square)](https://github.com/inzyhere/Mobster/releases/tag/v0.6.0-beta.20261229.52378902765)
[![Android](https://img.shields.io/badge/Android-10%2B-3ddc84?style=flat-square&logo=android&logoColor=white)](#get-the-beta)
[![Kotlin](https://img.shields.io/badge/Kotlin-native-7f52ff?style=flat-square&logo=kotlin&logoColor=white)](#for-developers)
[![Downloads](https://img.shields.io/github/downloads/inzyhere/Mobster/total?style=flat-square&color=e60032)](https://github.com/inzyhere/Mobster/releases)
[![Source available](https://img.shields.io/badge/license-source%20available-525862?style=flat-square)](LICENSE)

[Website](https://mobster.online/) · [See the app](#meet-mobster) · [Download](#get-the-beta) · [Give feedback](#help-shape-mobster)

<img src="docs/showcase/mobster-together.jpg" width="100%" alt="Illustrative lifestyle scene of three friends smiling and sharing a moment on a phone">

<sub>Illustrative AI-generated lifestyle photography, not a photograph of actual Mobster users.</sub>

</div>

## Meet Mobster

A native Android space for the things you love. One feed for discovery, dedicated experiences for video, Shorts and music, and room for the conversations around them.

<div align="center">

<a href="docs/showcase/reels-public.jpg"><img src="docs/showcase/reels-public.jpg" width="30%" alt="Actual Mobster beta Shorts feed"></a>
<a href="docs/showcase/music-public.jpg"><img src="docs/showcase/music-public.jpg" width="30%" alt="Actual Mobster beta music player"></a>
<a href="docs/showcase/profile-public.jpg"><img src="docs/showcase/profile-public.jpg" width="30%" alt="Actual Mobster beta creator profile"></a>

**Watch** · **Listen** · **Connect**

<sub>Actual screenshots supplied by the developer from the beta. Media and creator names shown belong to their respective owners; no endorsement is implied.</sub>

</div>

## What you can do

- **Discover something new.** Explore a mixed feed and search for videos across supported sources.
- **Stay in the moment.** Watch long videos, swipe through Shorts, and move between a full player and a compact player.
- **Make it your space.** Share photos, videos, audio and posts; browse creator profiles and follow people.
- **Keep the conversation going.** Like, comment, reply and share. Expressive media is being tested.
- **Find your next favourite track.** A dedicated music experience with queue and glass mini-player.
- **Come back anytime.** Keep history, playlists and downloads of supported, authorized media in your library.

Light and dark themes, native Android navigation and a floating glass bottom bar.

## See reactions in action

Explore the 47-second Mobster expressive media demo: search, select and share a reaction.

https://github.com/user-attachments/assets/e42a5306-bee9-4585-9cba-7ba72364dc67

[Download the demo (MP4)](https://github.com/inzyhere/Mobster/releases/download/v0.6.0-beta.20261229.52378902765/Mobster-KLIPY.mp4) · This silent development verification clip does not indicate KLIPY production approval.

## Get the beta

### [Download Mobster 0.6.0 Beta for Android ↓](https://github.com/inzyhere/Mobster/releases/download/v0.6.0-beta.20261229.52378902765/Mobster-owner-signed.apk)

**Android 10 or later · ARM64-v8a · 121 MiB · Signed APK**

1. Download the APK, then open it.
2. Follow the Android installation prompt. If needed, allow installation from the app you downloaded it with.
3. Open Mobster, explore and tell us what you think.

[Release notes and demo](https://github.com/inzyhere/Mobster/releases/tag/v0.6.0-beta.20261229.52378902765) · [All releases](https://github.com/inzyhere/Mobster/releases)

<details>
<summary>Verify the build</summary>

- Exact APK [source commit](https://github.com/inzyhere/Mobster/commit/5d64937bb71c89f68dc0ac8fca4bdf286868ba3d)
- SHA-256: `dc4d4d7edeae029c809b623cebe7a03232a77273767649df654443692856bde8`
- Signing certificate SHA-256: `44edc9ce858a7700a52f06dc7ec17cc8395fb733a37fc85f8637efab9a981eb2`
- [Build and test run](https://github.com/inzyhere/Mobster/actions/runs/52378902765): 463 Android JVM tests and 1,249 backend tests passed (122 optional backend skips); release lint, signature and delivered APK integrity verified.

</details>

> **Early beta.** Search coverage and provider playback vary. YouTube video uses the official visible embedded player in this build. Real-device validation of download/notification, rotation and profile changes continues. GIFs, stickers, clips and memes depend on provider production approval; the development key is limited to authorized testing. Live-streaming and other backend features may vary in availability. Download only media you're authorized to save.

Try [Mobster Video Search](https://search.mobster.online/) in your browser.

## Help shape Mobster

The best way to improve Mobster is to use it. Tell us what you loved, what got in the way, and what should feel better.

- [Report a bug or request a feature](https://github.com/inzyhere/Mobster/issues). Include your device, Android version and steps to reproduce.
- [Follow development on GitHub](https://github.com/inzyhere/Mobster) by starring or watching the repository.
- [Visit Mobster](https://mobster.online/) for the latest beta download.

## For developers

The Android client uses Kotlin, Jetpack Compose, Material 3 and Media3. The platform uses Python and PostgreSQL; discovery includes Rust indexing components.

```sh
git clone --branch feature/mobster-discovery-feed https://github.com/inzyhere/Mobster.git
cd Mobster
```

The development branch may differ from the exact public APK source linked above.

<details>
<summary>Project docs and local development</summary>

- [Android build configuration](app/build.gradle.kts) and [local Firebase setup](docs/MOBSTER_LOCAL_FIREBASE_CONFIG.md)
- [Product vision](docs/MOBSTER_PRODUCT_VISION.md) and [media platform design](docs/MOBSTER_UNIVERSAL_MEDIA_PLATFORM.md)
- [Design system](MOBSTER_BRAND.md)
- [Backend architecture](docs/backend-architecture.md) and [authentication](docs/MOBSTER_NATIVE_AUTH.md)
- [Video discovery roadmap](docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md), [search architecture](docs/MOBSTER_VIDEO_SEARCH_REPLACEMENT.md) and [music API](docs/MOBSTER_MUSIC_API.md)
- [Contribution guide](CONTRIBUTING.md) and [CLA](CLA.md): formal external code contribution intake is not yet open.
- [Private security reporting](SECURITY.md)

Use your own local development endpoints, credentials and signing configuration.

</details>

## Credits & license

Built with thanks to the maintainers of Kotlin, Jetpack Compose, Media3, PostgreSQL and other [third-party projects](docs/THIRD_PARTY_LICENSE_AUDIT.md).

Source-available under the [Mobster Development License v1.0](LICENSE), not an OSI-approved open-source license. Third-party components retain their respective licenses.

Copyright © 2026 SHAIKH IJMAM SHAIKH MUKHTAR · Maintained by [@inzyhere](https://github.com/inzyhere)
