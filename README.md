<div align="center">

<img src="web/public/assets/logo.svg" width="80" height="80" alt="Mobster logo">

# Mobster

**Discover. Watch. Listen. Save.**

Your favorite videos, Shorts, music and conversations in one native Android app.

<a href="https://github.com/inzyhere/Mobster/releases/download/v0.6.0-beta.20261228.52181922954/Mobster-owner-signed.apk"><img src="docs/showcase/download-beta.svg" width="248" height="52" alt="Download Android beta APK"></a>


[Website](https://mobster.online/) · [Explore features](#explore-mobster) · [Get the beta](#get-the-beta) · [Give feedback](#help-shape-mobster)

<img src="docs/showcase/beta-experience.svg" width="100%" alt="Mobster concept illustration of Discover, Shorts and Music on three Android screens">

<sub>Illustration of the Mobster experience, not screenshots or live content.</sub>

</div>

## Explore Mobster

| Experience | What you can do |
| :--- | :--- |
| **Discover** | Explore videos, find new creators and search across supported sources. |
| **Watch & Shorts** | Switch between regular video and an immersive vertical feed; enjoy dedicated viewing experiences. |
| **Music** | Listen with a dedicated music player, queue and compact mini-player. |
| **Connect** | Follow creators, publish posts, share media and join discussions with comments and reactions. |
| **Your library** | Return to watch history and playlists, save supported media for offline access. |

Designed around a consistent Android interface, in light and dark themes. We're building Mobster to bring discovering, creating and connecting closer together.

## Get the beta

### [Download Mobster 0.6.0 Beta for Android ↓](https://github.com/inzyhere/Mobster/releases/download/v0.6.0-beta.20261228.52181922954/Mobster-owner-signed.apk)

**Android 10 or later · ARM64-v8a · 119 MiB · Signed APK**

1. Download the APK from the link above.
2. Open the file and follow Android's installation prompt. If asked, allow installs from the app you used to download it.
3. Open Mobster and start exploring.

[Release notes](https://github.com/inzyhere/Mobster/releases/tag/v0.6.0-beta.20261228.52181922954) · [SHA-256 checksum](https://github.com/inzyhere/Mobster/releases/download/v0.6.0-beta.20261228.52181922954/SHA256SUMS.txt) · [All releases](https://github.com/inzyhere/Mobster/releases)

<details>
<summary>Build verification</summary>

- Exact [source commit](https://github.com/inzyhere/Mobster/commit/bc97a8888ec16a287093a78fa5123de99ee9b47e): `bc97a8888ec16a287093a78fa5123de99ee9b47e`
- SHA-256: `7678462f1d86d6a62575bcecbd94720d458f65a80d33d5be311db1ae0a230ef0`
- [CI run](https://github.com/inzyhere/Mobster/actions/runs/52181922954): 375 Android JVM tests and 62 Python regression tests passed; release lint and owner signature verified.
- Native player performance and the full device/provider compatibility matrix remain under real-device testing.

</details>

> This is an early beta, not a stable release. Search coverage and provider playback vary; YouTube video currently uses the official embedded player. Some social, GIF, live-streaming and notification features are still being tested or depend on backend availability. Downloads work with supported, authorized media.

Try [Mobster Video Search](https://search.mobster.online/) on the web. Results and coverage are still growing.

## Help shape Mobster

Test the beta and tell us what feels great, what feels broken, and what you'd love to see next.

- [Report a bug or suggest a feature](https://github.com/inzyhere/Mobster/issues) — include your Android version, device, and steps to reproduce.
- [Visit mobster.online](https://mobster.online/) — the home of Mobster.
- [Star the repository](https://github.com/inzyhere/Mobster) if you're interested in following its development.

## For developers

Mobster's Android client uses Kotlin, Jetpack Compose, Material 3 and Media3. Its shared platform uses Python and PostgreSQL; the video discovery pipeline also includes Rust indexing components.

```sh
git clone --branch feature/mobster-discovery-feed https://github.com/inzyhere/Mobster.git
cd Mobster
```

The current development branch can differ from the exact public beta source linked above.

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

## License

Source-available under the [Mobster Development License v1.0](LICENSE), not an OSI-approved open-source license. Third-party components retain their respective [licenses and notices](docs/THIRD_PARTY_LICENSE_AUDIT.md). Only access or save media you're authorized to use.

Copyright © 2026 SHAIKH IJMAM SHAIKH MUKHTAR · Maintained by [@inzyhere](https://github.com/inzyhere)
