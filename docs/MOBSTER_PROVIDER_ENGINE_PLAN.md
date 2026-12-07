# Mobster Provider Engine — Integration Plan

Status: baseline inspected; existing extraction contracts reused; curated repository ingestion awaits first approved repository URL.

## Goal

Keep Mobster's provider and repository infrastructure internal. The consumer UI presents unified discovery, recommendations, search results, playback and downloads. It does not expose a provider directory or repository-management UI.

This is an implementation detail, not a reason to remove legally required copyright, license, attribution or corresponding-source information.

## Existing Mobster baseline

The current feature branch already has:
- A bundled yt-dlp engine through Chaquopy/Python 3.11.
- Android Media3 playback and WorkManager downloads.
- A native public PeerTube adapter.
- URL handoff, Firefox bridge, share-sheet and media-session candidate paths.
- A shared playback/source-resolution lifecycle used by discovery surfaces.

Do not replace these working paths or introduce a second player/downloader merely to imitate another application.

## Verified existing Mobster implementation

The current branch already contains a provider-neutral extraction engine in `MobsterExtractionEngine.kt`:
- `ProviderAdapter`, `ProviderRegistry`, `Request`, `Descriptor`, and typed `Attempt` outcomes.
- Native direct-media, Reddit-public, PeerTube-public, Internet Archive-public, and public-page metadata adapters.
- A bounded yt-dlp fallback, concurrency limits, per-adapter timeouts, circuit-breaker cooldowns, and extraction metrics.
- `PlaybackStreamResolver` owns the shared resolution path and short-lived cache; Media3 and WorkManager remain the playback/download consumers.
- The Python yt-dlp bridge already has optional extractor-plugin archive validation and lifecycle tests. This is not the same format or runtime contract as CloudStream `.cs3` plugins.

Do not create a second provider registry or replace this engine. Extend it through explicit adapter registration and a reviewed compatibility layer.

The Home feed autoplay behavior was disabled in commit `408abf9`; feed visibility no longer starts playback. Explicit user play remains supported.

## Target architecture

1. **Provider registry** — internal inventory of enabled, disabled, versioned provider adapters and their capabilities.
2. **Provider contract** — common search, metadata/detail loading, and source-resolution interfaces with cancellation, timeouts and structured errors.
3. **Repository manager** — owner-controlled, curated repository definitions; no user-facing repository controls.
4. **Extension verification** — validate repository metadata, signatures/hashes where available, compatibility, permissions and licenses before accepting updates.
5. **Extraction adapters** — reusable resolvers for embedded media hosts, separate from site-specific provider logic.
6. **Source normalization** — convert provider outputs into Mobster's existing media-source model; preserve headers/cookies only when legitimately supplied for the user's own authorized session, and never steal credentials from other apps.
7. **Playback/download integration** — route normalized sources into the existing Media3 and download pipelines.
8. **Discovery aggregation** — deduplicate and rank content independently of provider identity; availability must be verified separately from search-result presence.
9. **Health and diagnostics** — internal per-adapter success/failure, latency, compatibility and circuit-breaker state. Never claim a source is playable until resolution succeeds.

## Extension execution policy

Do not execute arbitrary repository code merely because a repository URL was added. Prefer a constrained, versioned provider API and verified first-party/bundled adapters first. Any dynamic extension runtime must be separately threat-modelled, sandboxed where technically possible, permission-limited, and protected against malicious updates and supply-chain compromise.

## GPL and third-party compliance

CloudStream's checked-in LICENSE is GPL-3.0. Before copying any CloudStream implementation:
- Record exact upstream repository, commit/tag, source paths and copyright holders.
- Confirm the license for each copied module and transitive dependency.
- Preserve notices and mark modified files.
- Include the applicable license and corresponding source obligations for distributed derivative builds.
- Keep trademarks, icons, artwork, provider repositories and unrelated extension licenses separate.
- Do not assume every third-party provider repository is GPL-3.0 or safe to redistribute.

If Mobster incorporates covered CloudStream code into a distributed derivative, plan distribution and source availability around GPL-3.0. A hidden provider UI does not waive those obligations.

## Integration sequence

### Phase 0 — baseline and provenance
- Confirm branch head and working tree before edits.
- Inventory current source-resolution, extractor, player and download contracts.
- Pin the exact CloudStream upstream revision to study.
- Build a file-level reuse matrix and license inventory.

### Phase 1 — internal provider contract (existing foundation verified)
- Reuse the existing typed `ProviderAdapter` / `ProviderRegistry` / `Engine` contracts.
- Keep the existing yt-dlp and native public adapters as the baseline.
- Add explicit adapter registration hooks only where the first curated repository requires them.
- Add/extend tests for cancellation, timeout, deduplication, compatibility and error classification.
- Keep current UI and playback/download behavior unchanged.

### Phase 2 — curated repository ingestion
- Add only owner-approved repository URLs supplied by the project owner.
- Identify each repository's actual artifact format first. CloudStream `.cs3` plugins are compiled extensions and are not interchangeable with yt-dlp Python plugin archives.
- Prefer reviewed, pinned source adapters or a constrained manifest-driven adapter format over loading arbitrary third-party code.
- Parse and validate manifests without executing remote code.
- Check license, provenance, compatibility, integrity and update policy.
- Keep repository configuration out of consumer-facing screens.

### Phase 3 — source resolution and extractor reuse
- Add separately reusable extractor adapters.
- Normalize direct, HLS and DASH sources where supported.
- Route them through existing playback and download components.
- Do not bypass DRM, paywalls, private access controls or platform restrictions.

### Phase 4 — discovery integration
- Aggregate and deduplicate provider search results.
- Rank on relevance, quality, freshness and verified availability.
- Hide provider identities from ordinary consumer UI while retaining lawful notices and actionable error states.

### Phase 5 — verification
- Unit and integration tests for each adapter.
- Public, permission-safe URL smoke tests where stable fixtures exist.
- Verify player handoff, download queueing, retries and failure fallback.
- Record exact commit SHA and test evidence; do not claim untested device behavior.


## Initial third-party repository audit (2026-12-08)

See [`docs/PROVIDER_REPOSITORY_AUDIT.md`](PROVIDER_REPOSITORY_AUDIT.md) for the source-level findings. Key decisions:
- CNCVerse and Adfree currently expose compiled CloudStream `.cs3` artifacts in their build branches, not readable provider source in their inspected default branches. Do not execute or import these binaries into Mobster.
- Adfree appears to be a modified/repackaged CNCVerse catalogue, not a third independent provider ecosystem. Its README's no-ads claims remain unverified; its manifest still lists a `SubscriptionManager` plugin.
- CSX has readable Kotlin provider modules and declares GPL-3.0-or-later, but is on hiatus. Its helpers sometimes follow redirects to resolve final media URLs; do not classify every HTTP redirect as an ad or block redirects globally.
- No third-party provider implementation or binary has been copied or imported. No Mobster runtime behavior changed during this audit.
- Next integration work must select a provider only after source provenance, license/dependency, and lawful-access review, then port it behind the existing `ProviderAdapter` contract with tests.

## Non-goals

- No promise that every website or URL will work.
- No DRM circumvention, cookie theft, TLS interception or private-app scraping.
- No provider/repository browser in the consumer UI.
- No blind replacement of Mobster's current media stack.
- No APK build as part of this integration unless separately requested.
