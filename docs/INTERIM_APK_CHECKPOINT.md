# Interim Mobster APK checkpoint

This debug APK is intended for an early on-device inspection of the current Mobster Android implementation.

It is not a production release. Creator-media processing, trusted scanning infrastructure, production deployment, full browser tab/private mode support, staff moderation UI and physical-device validation remain incomplete.

Source branch: `feature/mobster-discovery-feed`.

## Current Android preflight

The existing Termux script now accepts `--check` (local toolchain diagnostics only, no project build or QuickJS download), and `--compile-only` (explicitly invoked Kotlin compile task, no APK assembly or test suite). The default still builds a debug review APK, not a production release. Public API origins can be supplied explicitly through MOBSTER_ACCOUNT_API_URL and MOBSTER_SEARCH_API_BASE_URL environment variables, otherwise existing Gradle properties remain in effect. Do not use the peer-directory URL as a search origin. Actual toolchain/dependency resolution, Kotlin compiler output and on-device behavior are not verified by this source review. No APK build performed.
