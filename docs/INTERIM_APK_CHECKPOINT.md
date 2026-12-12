# Interim Mobster APK checkpoint

This debug APK is intended for an early on-device inspection of the current Mobster Android implementation.

It is not a production release. Creator-media processing, trusted scanning infrastructure, production deployment, full browser tab/private mode support, staff moderation UI and physical-device validation remain incomplete.

Source branch: `feature/mobster-discovery-feed`.

## Current Android preflight

The existing Termux script now accepts `--check` (local toolchain diagnostics only, no project build or QuickJS download), and `--compile-only` (explicitly invoked Kotlin compile task, no APK assembly or test suite). The default still builds a debug review APK, not a production release. Public API origins can be supplied explicitly through MOBSTER_ACCOUNT_API_URL and MOBSTER_SEARCH_API_BASE_URL environment variables, otherwise existing Gradle properties remain in effect. Do not use the peer-directory URL as a search origin. Actual toolchain/dependency resolution, Kotlin compiler output and on-device behavior are not verified by this source review. No APK build performed.

Python compatibility: Chaquopy 17.2 requires matching host/target major and minor versions. Default stays 3.11; for a Termux host with Python 3.14 explicitly run `MOBSTER_PYTHON_VERSION=3.14 CHAQUOPY_HOST_PYTHON=python bash scripts/build-android-termux.sh --compile-only`. The script passes the absolute interpreter and selected version to Gradle. The pinned yt-dlp dependency is unchanged. Python 3.14 package-wheel resolution and actual runtime behavior are unverified; do not treat this as a production runtime upgrade. No build or test was run by this change.

The Python 3.14 compile attempt reached Chaquopy dependency installation but could not resolve a compatible Brotli distribution required by the yt-dlp default extra. The 3.14 opt-in now installs the same pinned yt-dlp core without optional extras. The default 3.11 dependency set is unchanged. This is a compile-review configuration only: playback/extraction functionality (including optional network codecs and JavaScript challenge support) is not verified. No APK or test was run by this change.

Device review reported a truncated ModuleNotFoundError in metadata and stalled Shorts. Source inspection confirmed an unconditional `requests` import in ytdlp_bridge, missing as an explicit requirement in the Python 3.14 compatibility configuration. Added requests to both targets; the exact missing module on the device was not confirmed. Added bounded official YouTube player initialization timeout, error/retry/open-original handling and release of replaced WebViews; no change to provider access restrictions. Limited repeated Shorts discovery failures, fixed audio/video transition reuse and refresh of audio queue playback options. Actual package resolution, APK compilation and playback on physical device remain unverified. No build run.

## Account and search launch gates

The debug review build may have blank API origins; it now reports that configuration explicitly, keeps guest access, and avoids retrying an unconfigured Web tab. The release pre-build task checks that both origins are provided and that the production Python runtime is selected. These are configuration checks, not live readiness checks. The existing Render API and directory are on the free plan; the directory is not a web search endpoint. Native identity/profile/library tables were absent in the latest read-only production check. Do not silently substitute the directory, fake listings, legacy auth, or an experimental third-party search service in release builds. Production database migrations, actual passkey configuration, approved persistent search hosting and live end-to-end verification remain deployment blockers. No production database or hosting changes were made by this patch; no APK was built.

## Migration ledger reconciliation (2026-12-11)

Read-only production inspection confirmed the migration 014 index definition and that the recorded checksum is SHA-256 of the exact complete historical SQL file, rather than the normalized execution body. Accept only this specific historical digest for the unchanged file in both the runner and readiness check; do not rewrite the ledger, modify the migration, or rerun it. Migrations 015–018 still lack recorded checksums; 020–030 remain pending. Production writes and full rollout validation have not been performed.

## Feed reference and legacy schema inspection

The latest user-supplied YouTube light/dark screenshots are inspiration, not a replacement for Mobster branding or navigation. Home cards retain full-width media, add a solid themed metadata surface with rounded lower corners and clearer separation, and use a thumbs-up icon and filled saved state. Restore the existing non-live dislike action in the overflow menu. No fabricated creator dates, counts, comments or nonfunctional controls are added. Android compilation and device review remain pending.

Read-only production inspection of migrations 015–018 found the expected storage-location columns, constraints and indexes; creator profile length and avatar constraints; and both enabled publication triggers with the expected gate and receipt logic. These four versions still have NULL ledger checksums; no production ledger writes were made. The 020–030 rollout still requires isolated validation and explicit production cutover.

## Native migration rehearsal checkpoint

The existing Neon Free project now has a separate production-derived branch named `mobster-native-migration-rehearsal`. Both production and rehearsal remain at version 019; the connector rejected execution of migration 020. No production or rehearsal migration was applied. Use the documented authorized administration workflow only, with the selected rehearsal database explicitly verified; do not enable automatic migrations on the API. The migration runner now validates all file digests, unknown ledger versions and out-of-order gaps under its advisory lock before pinning historical checksums or executing pending SQL. Regression tests are added but not executed here. The verified legacy 014 raw-file checksum remains supported.
