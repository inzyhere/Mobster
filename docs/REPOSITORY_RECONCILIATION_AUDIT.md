# Repository Reconciliation Audit

Audit date: 2026-11-24
Repository: `inzyhere/UniversalVideoExtractor`
Primary working branch: `feature/mobster-discovery-feed`
Audit scope: all six repository branches, documentation inventories, branch divergence, open PR state, workflow history, and key Mobster product specifications.

## Executive finding

The repository contains a substantial Mobster backend and Android feature foundation, but the project is not yet a coherent, validated Mobster product. Work is split across divergent branches; the active branch's completion tracker has stale inventory values; product proposals are mixed with implementation records; the Home full-length feed redesign remains explicitly proposal-only; and recent GitHub Actions history provides no successful-run evidence in the inspected 200-run window.

No branches were merged, deleted, reset, or rewritten during this audit. No workflow was dispatched. No tests, builds, emulator checks, APK builds, or deployments were run.

## Branch inventory at audit

| Branch | Head | Tracked files | `docs/` files | Interpretation |
|---|---|---:|---:|---|
| `feature/mobster-discovery-feed` | `039afc9599b0cfe0beb77354e003cebf38dd0930` | 161 | 25 | Primary Mobster integration branch |
| `fix/playback-shorts-stability` | `bf049a5c32b3f52259ab696f90e3f4b6b8dde805` | 85 | 8 | Earlier playback/Shorts line; inspect for unique fixes |
| `main` | `b7241d1e0caded26442caf4c60f2dae78d034686` | 37 | 1 | Legacy Vidzap baseline |
| `mobster/browser-search-v1` | `22e39d7d3853c9a65ddc67383a23a43f2ff0868a` | 37 | 1 | Earlier browser/search experiment |
| `recovery/f8bc40a-playlist-playback` | `16252b78d6ae833ade1b1a61cd94b477ad8a0255` | 83 | 8 | Playback/download recovery line |
| `research/vidmate-apk-analysis` | `59084da5a9b98f8f3ada0abc667d33c7affba146` | 48 | 2 | Research and analysis line |

Counts are recursive Git tree blob counts at the audit checkpoint. The active branch count corrects the older tracker inventory of 158 files / head `79f09e83`.

## Branch and PR state

- The active branch is not merged into `main`.
- PR #4, “Mobster: discovery, playback and native UI refinements”, remains open and draft, targets `main`, and GitHub reports `mergeable: false`.
- PR #4's own description says Android CI and a real-device 5G download test remain required.
- The branch comparison showed large divergence. Do not merge whole historical branches by name or file count. Reconcile by commit ancestry and file-level changes, then selectively cherry-pick or port only changes that are proven absent and still correct.
- No destructive branch operation is approved by this audit.

## Documentation findings

### Active branch documentation set

The active branch has 25 files under `docs/`. It includes product vision, architecture, OpenAPI, privacy/security, visual system, Home feed proposal, Pulse specification, and the completion tracker.

### Drift and ambiguity

1. The completion tracker inventory is stale: it records active head `79f09e83...` and 158 files, while the audit head is `039afc95...` and 161 files.
2. The Home full-length feed UX document is a proposal, not implementation evidence. It explicitly says not to change the Home feed until the interaction model and acceptance criteria are reviewed. This is a direct explanation for the old Home experience persisting.
3. The visual-system document defines a design contract; it does not prove every screen has been migrated.
4. Historical APK workflow documentation remains in the tracker but is marked as superseded by the local Termux build. The historical section should remain clearly labelled, not mistaken for the current path.
5. The tracker contains implementation claims alongside explicit “not yet verified” and “not deployed” boundaries. These statuses must remain separate.

## Workflow history

GitHub reported 5,477 workflow runs in the repository at the time of inspection.

For the two most recent pages inspected (200 runs total):
- Newest page: 91 failures, 9 cancellations, 0 successes.
- Previous page: 95 failures, 5 cancellations, 0 successes.

The newest inspected run was `45254622381`, run number 4951, for workflow “Validate Mobster and optionally build Android APK”, associated with commit `a936b684...`. It failed in about four seconds. Its job record had runner ID 0 and no execution steps, so the available evidence does not establish a compiler/test failure. The run is also older than the current active branch head.

Interpretation: the inspected recent history contains no successful validation evidence, but the run records do not identify a reliable common root cause. Do not claim that all 5,477 runs failed; only the two inspected 100-run pages had the counts above.

Current workflow design removes automatic push triggers from the main Android and Functions validation workflows. Pull-request/manual validation remains separate. The local Termux APK script is the current review APK path because Actions artifact storage is exhausted. No new workflow was dispatched during this audit.

## Product implementation reality

| Area | Source evidence | Remaining evidence gap |
|---|---|---|
| Authentication | Firebase Auth, Google Credential Manager, identity API | End-to-end account/session and device validation |
| Profiles/social | Profile APIs, username discovery, follow/block/report, audio/text posts | Full product UX and cross-client parity |
| Home feed | Discovery/source resolution, caching and player integration | Full approved Home redesign and screen-level acceptance |
| Shorts | Discovery and playback components | Device regression and reliability validation |
| Live | Live discovery and playback identity | Official status adapters beyond YouTube |
| Pulse | Backend moments, privacy threshold, Android overlay and provider verification | YouTube secret provisioning, device validation and scalable aggregate fan-out |
| Downloads | Queueing, WorkManager, resumable transfer and torrent work | Full device/network regression and review of historical branch fixes |
| Web/iOS | Shared API and architecture | Clients are not present |
| Staff tools | Backend permission/API groundwork | Dedicated admin/manager/employee panels are not present |

Pulse's own specification describes an initial implementation slice, not a production-ready service. The current aggregate model still writes shared aggregate documents per participation change and is explicitly marked as a scale blocker. Only YouTube has an official live verification adapter; unsupported providers fail closed.

## Reconciliation work order

1. **Correct the source of truth:** update the completion tracker inventory and establish a canonical status vocabulary: approved, proposal, implemented-source, test-passing, device-verified, deployed.
2. **Branch archaeology:** compare unique commits and paths from the playback, recovery, browser-search and research branches against the active branch. Build a candidate change ledger; do not merge until each candidate is reviewed for overlap, obsolescence and regressions.
3. **Product contract:** turn the Home feed proposal and visual system into explicit acceptance criteria, retaining locked Palette 01 and both appearances. Do not invent a replacement design.
4. **Android integration audit:** inspect actual root navigation and each screen against the product contract; identify old Vidzap screens, missing Mobster integrations, duplicate flows and dead paths.
5. **Feature integration:** prioritize Home feed, authentication/session lifecycle, profiles/social, Live/Pulse, notifications, downloads/playback and the required discovery tabs. Preserve existing working downloader/player functionality.
6. **Validation:** only after implementation is integrated, run backend tests, static Python checks, Android compilation and device tests in stages. Keep production deployment separate and require explicit approval.
7. **Review APK:** generate the local Termux APK only when the app reflects the integrated Mobster experience and the corrected ARM64 AAPT2 build path has been confirmed.

## Explicit completion criteria

This reconciliation is not complete until:
- all six branches have a commit/path-level disposition (integrated, intentionally retained, or rejected with reason);
- documentation inventory and statuses match the actual source;
- the Android navigation/screens meet approved product acceptance criteria;
- critical feature flows have automated and device validation evidence;
- the active branch has a reproducible successful Android review build;
- the completion tracker records exact commits and evidence;
- no production deployment or destructive branch operation occurs without approval.

## Evidence and limits

This is a GitHub source/history audit. It is not a local checkout, compiler run, emulator session, production configuration inspection, or penetration test. GitHub API snapshots and branch heads can change after this audit. Recheck refs before any cherry-pick, PR update, merge, or release action.


## Branch archaeology: unique-path disposition (2026-11-24)

Recursive tree comparison against the active branch found only five paths present on historical branches but absent from `feature/mobster-discovery-feed`:

| Historical branch | Unique path | Disposition |
|---|---|---|
| `fix/playback-shorts-stability` | `CreatorSubscriptions.kt` | Do not port as-is: this is device-local SharedPreferences follow state, while the active Mobster social graph is server-authoritative. Porting would create a second, unsynchronized follow system. |
| `fix/playback-shorts-stability` | `ShortsPlayerActivity.kt` | Do not port as-is: active branch has `ShortsSearchPlayerActivity.kt` and the current Shorts navigation/player path. A second Activity is likely duplicate routing; inspect call sites/history only if a missing entry path is later proven. |
| `fix/playback-shorts-stability` and `recovery/f8bc40a-playlist-playback` | `scripts/build-apk.sh` | Retain historically, do not port: it is a Codespaces/Linux build script, runs Python tests and Gradle, writes local.properties, and is not the current Android ARM64 Termux path. Current path is `scripts/build-android-termux.sh`. |
| `research/vidmate-apk-analysis` | `.github/workflows/vidmate-analysis.yml` | Keep isolated on the research branch: it is an APK decompilation/analysis workflow, not application runtime code or required Mobster CI. |

The `mobster/browser-search-v1` tree has no paths absent from the active branch. The `recovery/f8bc40a-playlist-playback` branch's only unique path is the historical Linux APK build script. This is a unique-path disposition, not yet a complete commit-by-commit review of every divergent historical commit or same-path content change.

## Branch archaeology: same-path differences

GitHub branch comparisons report substantial divergence and large changed-file sets because the branches do not share a simple linear history. The active branch contains most of the later Mobster additions, while older branches contain earlier variants of many same-path files. Do not cherry-pick entire branches or treat the comparison's ahead/behind count as a count of missing product features. Remaining work is to inspect candidate commits and same-path patches for any bug fix that was not superseded by the active implementation.


## Implementation updates after initial audit

The Home feed proposal has been approved and its first layout slice is implemented on the active branch. The Home list now uses full-width media, tighter spacing and a 16:9 fallback; permanent creator/source/action rows were removed and replaced with media overlays and overflow metadata/actions. YouTube OAuth-backed video rating and channel subscription were retained in the overflow menu. Live Home cards suppress like/dislike/save actions so Pulse remains the only live audience expression. Relevant commits: `c4c1704cbb910290f63694c9ed83cd3f17543675`, `fef0443f401ffde98481ea4bd0fbffefd1132309`, `2e7d04665adca285609c940d7583ceecee3db94c`, `e5157a1ddc8a893349fb1ad896026d5fc991c5ca`.


## Review-build continuity and product preservation

The Home feed refactor retains the existing YouTube OAuth-backed like/rating and channel subscribe/unsubscribe actions in the overflow menu. Non-YouTube cards no longer present the old device-local SharedPreferences follow toggle as a Mobster server relationship. Existing playback routing, player instances, Pulse provider identity, download action, share action, source/license links, and creator-channel links remain wired in the updated card source. This is static source inspection only; compile and device behavior remain unverified.

The Home player overlay now has source-level auto-hide/reveal state: it stays visible while paused, is revealed by player interaction, and hides after about three seconds of active playback. This is not yet compiler/device verified. Commits: `a48bf3d0d78c600015c97e5b97f7da0e4a192fb0`, `8b3b55b270634f8c5f8a09210df454ea14ec006c`.

The Home-feed source checkpoint at `76300e1d618371987b31a16a2749d3b593bf3535` passed static source-presence checks for the main interaction requirements, including automatic `popular videos` search and the dedicated Live search tab. The video-details dialog now exposes full title, creator, platform, source and license. No Kotlin compiler or device verification has been run.


## Sampled same-path history reconciliation (2026-11-24)

Reviewed high-signal recent commits from the historical playback/recovery/browser/research branches against the active source:

- Shorts canonical deduplication and short-form candidate filtering are present in active `ShortsFeedScreen.kt`.
- YouTube authenticated like/dislike/unlike rating synchronization is present in active Shorts actions.
- Pause-aware Shorts/player control state is present in the active player implementation.
- YouTube subscription actions use an explicit desired subscribed state in the current UI path; active Home overflow preserves the existing subscribe/unsubscribe API path.
- Home feed engagement carries stable item positions and thumbnails in the current feed source.
- Browser activity and share-payload routing exist in the active manifest/source.
- Native playback source headers and retry/recovery logic exist in the active player/resolver source.

These sampled fixes are present in active source; the historical commits themselves were not cherry-picked. This does not replace exhaustive same-path patch review for every divergent commit. The historical branch's old APK script and duplicate Shorts activity remain intentionally unported.

## Android primary-screen source inventory

- **Home:** Mobster discovery feed; first full-width media-first implementation slice is now present, with overlay auto-hide/reveal and video details. Not compiled/device-verified.
- **Search:** default query is `popular videos`; tabs include All, Videos, Music, Shorts and Live.
- **Shorts:** dedicated immersive feed/player with deduplication and YouTube rating sync in source.
- **Downloads:** WorkManager and torrent transfers; header now uses the shared Mobster editorial page heading (commit `2c2aab773a85489594cdea1a3902e7a6d634509f`).
- **Settings:** shared Mobster page heading and grouped preferences.
- **Me:** profile picture/display-name editing, account sign-in, social relationships, posts, following feed and notification settings/inbox.
- **Browser/player:** built-in browser media detection and shared native/embedded playback path.

This is a source inventory, not a claim that every flow is fully integrated or verified. Dedicated web/iOS and staff-panel clients remain absent from the active branch.

## Pull request and current-checkpoint status

At the current reconciliation checkpoint, PR #4 reports 2,840 commits, 143 changed files, +47,915/−696 lines, remains open and draft, and GitHub reports it as not mergeable. The current active branch head `11403f73d3fcfc6ceb9685f127e40d641e3b9877` has no combined status checks reported. This supports keeping the PR draft and not merging until a safe integration strategy and actual validation evidence exist.

Documentation audit also found and corrected a misleading OAuth constant name: `PLAYLIST_WRITE_SCOPE` represented `youtube.force-ssl`, which is used for subscription and video-rating writes, not only playlists. The constant is now `YOUTUBE_WRITE_SCOPE` and the platform engagement document distinguishes the read-only scope from the write-capable scope.


## Documentation set classification

The active branch's 26-document set is now classified as follows:

| Document group | Files | Authority / status |
|---|---|---|
| Product requirements and locked boundaries | `MOBSTER_PRODUCT_VISION.md`, `MOBSTER_VISUAL_SYSTEM.md`, `MOBSTER_PULSE_SPEC.md`, `MOBSTER_PLATFORM_EXTENSIBILITY.md`, `MOBSTER_PLATFORM_ENGAGEMENT.md` | Product and interaction constraints; use as normative requirements |
| Architecture and privacy | `adr/0001-platform-independent-modular-backend.md`, `platform-architecture.md`, `backend-architecture.md`, `privacy-security-baseline.md` | Architecture/security contracts; source implementation and deployment must be verified separately |
| Media/playback implementation specifications | `MOBSTER_EXTRACTION_ENGINE.md`, `MOBSTER_INSTANT_PLAYBACK_ENGINE.md`, `MOBSTER_FAST_PLAYBACK_AND_EXTRACTION_ROADMAP.md`, `MOBSTER_UNIVERSAL_MEDIA_PLATFORM.md`, `platform-extraction.md`, `MOBSTER_HOME_VIDEO_FEED_UX_PROPOSAL.md` | Implementation direction plus explicit incomplete/verification boundaries; Home proposal is now approved/in progress |
| API and operations | `openapi-v1.yaml`, `MOBSTER_FIREBASE_DEPLOYMENT.md` | API contract and manual deployment procedure; neither proves production deployment |
| VidMate research | `VIDMATE_REVERSE_ENGINEERING.md`, `vidmate-reverse-engineering.md`, `VIDMATE_MOBSTER_IMPLEMENTATION_MAP.md`, `VIDMATE_MOBSTER_INTEGRATION_PLAN.md`, `VIDMATE_RECOMMENDATION_RECONSTRUCTION.md` | Static research and independent implementation guidance; not authorization to transplant proprietary code or endpoints |
| Progress and audit | `MOBSTER_COMPLETION_TRACKER.md`, `REPOSITORY_RECONCILIATION_AUDIT.md` | Living implementation/evidence ledger; keep exact SHAs and test/device/deploy status current |
| Extractor plugin contract | `MOBSTER_EXTRACTOR_PLUGINS.md` | Optional plugin architecture and security contract |

The main documentation ambiguity identified in this pass was the missing explicit current-status/validation section in `MOBSTER_INSTANT_PLAYBACK_ENGINE.md`; it has now been added. Other core documents consistently distinguish source implementation from measured, built, device-verified, and deployed status. Research documents remain historical reference material and should not be treated as current product requirements.

Profile-screen integration was extended: the Me header now displays the authenticated username when available, and profile metadata/photo responses are guarded against Firebase account changes. Commit: `e848b6acb49453c6fb71ce1eddac134c1bda704e`. This remains source-only until compiled and device-tested.

Authentication/profile UX received a small integration improvement: signed-out users now have a visible “Sign in to Mobster” quick action in Me, leading to the existing Google/Firebase account section. The profile header displays the public username when available and guards account-switch responses. Commits: `e848b6acb49453c6fb71ce1eddac134c1bda704e`, `a32b5efb387cb78dd2f6805e60d1113353cf075e`.
