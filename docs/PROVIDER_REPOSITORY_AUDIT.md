# Curated CloudStream Repository Audit

Audit date: 2026-12-08
Target Mobster branch: `feature/mobster-discovery-feed`
Baseline commit before this audit: `718ba378bf75797e6f829387e0dc26c6b50b3bec`

## Scope

Initial review of the three owner-approved candidate repositories:
- https://github.com/NivinCNC/CNCVerse-Cloud-Stream-Extension
- https://github.com/Adhi-haran/adfree-cloudstream-repo
- https://github.com/SaurabhKaperwan/CSX

This is a source/provenance audit, not a security certification or a claim that any provider currently works.

## Findings

### CNCVerse

- The default `master` branch exposes a README and Logos directory; no provider source tree or root LICENSE was found in the inspected root listing.
- The `builds` branch publishes a CloudStream repository manifest and compiled `.cs3` artifacts with SHA-256 hashes and metadata.
- README lists 46 plugins. It labels HDO broken and Bilibili geo-restricted.
- The compiled `.cs3` artifacts are not Mobster's Python yt-dlp plugin archive format and must not be installed or executed by Mobster.
- No provider code is approved for copying yet. Obtain the matching source and license/provenance for each candidate before reuse.

### Adfree CloudStream Repo

- The default `main` branch exposes a README and Logos directory; no provider source tree or root LICENSE was found in the inspected root listing.
- The `builds` branch publishes a separate manifest and compiled `.cs3` artifacts.
- README claims removal of forced browser, subscription and Telegram redirects/popups. This is a maintainer claim, not independent verification.
- The inspected manifest still includes a `SubscriptionManager` plugin. Its presence does not prove that ads are active, but it means the "100% ad-free" claim cannot be accepted without examining the artifact and its behavior.
- Manifest entries identify several plugins as originating from CNCVerse and use CNCVerse artwork. This appears to be a modified/repackaged CNCVerse catalogue, not an independent third provider ecosystem.
- Do not treat the compiled artifacts as source code or execute them in Mobster.

### CSX / Megix

- The repository contains readable Kotlin provider source modules including Bollyflix, CineStream, MoviesDrive, Moviesmod and VegaMovies.
- README declares GPL-3.0-or-later and marks the repository as on hiatus.
- Source search confirms that the Bollyflix module targets a third-party movie-streaming site (the provider's configured domain is `bollyflix.frl`). CineStream's registry dispatches to several similarly named movie-source providers.
- The GPL licence governs reuse of covered code; it does not grant permission to access, stream, or redistribute the underlying films and shows.
- These modules are therefore not approved for Mobster integration absent clear authorization for the content sources. No code was copied.
- Some modules depend on CloudStream-specific APIs and helper libraries. They require a deliberate port to Mobster's contracts, not direct source inclusion.
- Preserve GPL notices and corresponding-source obligations if GPL-covered code is ever incorporated.

### Official CloudStream extensions

- The official `recloudstream/extensions` repository contains Dailymotion, Internet Archive, Invidious, Twitch and YouTube modules.
- Its Dailymotion provider uses the legacy `api.dailymotion.com` endpoint and CloudStream's `loadExtractor` helper. This is not directly compatible with Mobster's adapter interface.
- Current Dailymotion API v2 documentation requires an OAuth bearer access token for API calls. The older legacy API documentation describes a public API key requirement. Do not assume the old CloudStream implementation works against the current API or that an extractor helper is reusable.
- The inspected repository root did not expose a LICENSE file. Do not copy its implementation unless an applicable licence/permission is established.
- Dailymotion's official player/embed route may be evaluated separately, but it is not equivalent to a native direct-stream adapter and must respect the publisher's embed settings and platform advertising behavior.

## Mobster integration decision

1. Keep Mobster's existing `MobsterExtractionEngine.ProviderAdapter` and `ProviderRegistry`. Do not create a second registry.
2. Do not load remote `.cs3` binaries or execute arbitrary repository code.
3. Do not add blanket HTTP redirect blocking. Distinguish unwanted navigation (browser/intent/popup/marketing destinations) from server redirects needed to resolve a media stream.
4. Port only reviewed provider logic with clear provenance and permission to reuse, and only for content sources that are lawful to access. Do not bypass DRM, paywalls, authentication, or access restrictions.
5. Normalize only public, authorized stream URLs into Mobster's existing playback/download pipeline.
6. Test provider search, detail loading, stream resolution, redirect behavior, popup/external-intent behavior, and playback before enabling a provider.
7. Keep repository/provider identities out of ordinary consumer UI while retaining required legal notices.

## Current status

- Repository manifests and high-level source availability inspected.
- No third-party plugin binaries imported.
- No third-party provider implementation copied.
- No new provider selected from the audited CloudStream repositories: the CSX movie-source modules lack demonstrated content authorization; the official Dailymotion source has unresolved source-licence and current-API compatibility requirements.
- Mobster already has native public adapters for PeerTube and Internet Archive; avoid duplicating these without a concrete capability gap.
- No Mobster runtime behavior changed by this audit.
- Next: evaluate an independently documented, public and authorized source/API (or an official embed integration) and verify its current access contract before writing an adapter.

## Implementation update (2026-12-08)

Commit `28be9f73e7743408a67c2831cb62c79854b8d883` adds a conservative `AdNavigationPolicy` to Mobster's existing `PublicPageMetadataAdapter`.

- Known advertising/tracking destination hostnames are rejected at the initial public-page URL.
- If the HTTP client follows a redirect to a known advertising/tracking hostname, the final destination is rejected.
- Extracted HTML metadata candidates pointing to known advertising/tracking hostnames are skipped.
- Ordinary redirects remain enabled because legitimate hosts use redirects to reach media/CDN URLs.
- This is a narrow hostname denylist, not a universal ad blocker. It does not guarantee removal of ads embedded in media players or ads served from first-party domains.
- No CloudStream `.cs3` binary has been imported and no third-party provider source has been copied.
- This change has been committed but not compiled or device-tested in this session.

### Redirect validation hardening (2026-12-08)

Commit `9790275b1bc70f8b6c295d600a7a2ce0b0f77bee` changes the generic public-page adapter to follow HTTP redirects manually instead of allowing `HttpURLConnection` to follow them automatically.

- Each redirect target is resolved relative to the current URL and validated before a connection is made to that target.
- Known advertising/tracking hosts and invalid/non-HTTP(S) destinations are rejected before the next request.
- HTTPS-to-HTTP downgrade redirects are rejected.
- Redirect chains are capped at five hops.
- Normal public redirects to legitimate media/CDN hosts remain supported.
- This protection currently applies to `PublicPageMetadataAdapter`; other native adapters have their own HTTP behavior and have not all been migrated to a shared redirect policy.
- Compilation and automated/device tests have not yet been run for this change.

## CSX module-by-module source review (2026-12-08)

The CSX source tree was inspected beyond the README. This is a static source review; no target websites were probed and no provider was runtime-tested.

### Bollyflix
- The provider scrapes a third-party movie/series site and resolves outbound download-link pages. Its source includes a separate link-decoding/resolution path.
- It also enriches title metadata through a Cinemeta-compatible endpoint.
- Decision: do not port its media-site scraper or link resolver without evidence that the underlying catalogue and media are authorized for Mobster to access. The metadata enrichment endpoint can be assessed independently.

### MoviesDrive
- The provider scrapes a third-party movie/series site, performs site-specific search/detail parsing, and follows outbound episode/download pages.
- It enriches metadata through an AIO metadata endpoint.
- Decision: no site scraper or media-link resolver approved. Metadata enrichment is separable and can be reviewed independently.

### Moviesmod / TopMovies
- The provider scrapes third-party movie/series pages and follows episode/download link pages. A related TopMovies class inherits the same base provider behavior but changes the source domain.
- It uses CloudStream-specific helpers and a Cloudflare challenge helper.
- Decision: no scraper, challenge-solving behavior, or media-link resolver approved. Do not port access-restriction circumvention. Metadata enrichment is separable.

### VegaMovies / RogMovies
- The providers scrape third-party movie/series pages and resolve links through external host pages. RogMovies inherits the VegaMovies provider implementation with a different source domain.
- Metadata is enriched through a Cinemeta-compatible endpoint.
- Decision: no site scraper or host-link resolver approved. Metadata enrichment is separable.

### CineStream
- The CineStream catalogue/search/detail path uses Cinemeta-compatible and Kitsu catalogue/metadata endpoints. This is distinct from the media-source resolution subsystem.
- CineStream's separate source registry includes a large set of third-party resolvers, torrent sources, and subtitle providers. Its code also contains account/token-dependent paths (including Showbox) and Cloudflare challenge/cookie handling.
- CineTmdb uses TMDB's API for catalogue and metadata, but its load-link path also dispatches into the same third-party source-resolution subsystem. The TMDB API key is supplied through that project's BuildConfig; Mobster cannot assume it can reuse that credential.
- CineSimkl uses Simkl API credentials and account/sync functionality, and also dispatches into the shared source-resolution subsystem.
- Decision: the catalogue/metadata portions are candidates for a separate API integration review, not a direct port. The source registry, torrent resolvers, account/token-dependent resolvers, challenge-solving code, and subtitle aggregation are not approved for import as a bundle.

### Cross-cutting technical and provenance findings
- The five modules depend heavily on CloudStream's MainAPI, response models, request helpers, extractor registry, settings, and coroutine utilities. They are not drop-in Kotlin libraries for Mobster's ProviderAdapter.
- CSX's GPL-3.0-or-later notice permits reuse of covered code under GPL terms; any incorporation must preserve notices and comply with corresponding-source and distribution obligations. This does not grant rights to third-party media, websites, or services.
- Some providers fetch their active domains from a separate SaurabhKaperwan/Utils urls.json. This creates a remote configuration and domain-trust dependency that Mobster must not silently inherit.
- Static inspection is not proof that any configured domain, API endpoint, credential, or resolver currently works or is authorized.

### Updated integration decision
1. Do not bulk-port the five CSX modules or their shared extractor registry.
2. Keep the metadata/catalogue candidate set separate: TMDB, Cinemeta-compatible catalogues, Kitsu, and Simkl each need an independent review of current API terms, credentials, rate limits, and data attribution.
3. Do not reuse CSX-embedded API credentials or mutable domain configuration. Mobster must use its own authorized credentials/configuration, if any.
4. Do not import challenge-solving, authenticated account, token-dependent, torrent, or third-party host-resolution paths as part of a generic provider integration.
5. Only after a metadata API passes its own review should it be implemented as a native Mobster adapter using the existing registry and typed contracts.
6. No CSX code has been copied and no Mobster runtime code has been changed by this module review.

### CineStream source-registry inventory (2026-12-08)

- The current CineStream ProviderRegistry.kt contains 63 ProviderDef entries: 3 explicitly marked torrent sources, 2 subtitle providers, and 58 other media-source entries.
- The 58 non-torrent/non-subtitle entries are not thereby approved or classified as lawful/public; each still requires inspection of its implementation, endpoint, credential model, redirect behavior, and content authorization.
- This inventory is not a per-resolver security review. Individual resolver implementations remain pending and must not be treated as approved for import.
- The 63-entry registry is a strong reason not to bulk-port CineStream into Mobster. Any candidate must be isolated and assessed on its own.
### CineStream resolver implementation review — first pass (2026-12-08)

Static inspection of CineStreamExtractors.kt confirms that the registry's non-torrent/non-subtitle entries are implemented as media-source lookup and link-resolution functions, not general public video APIs. The code dispatches by title/IMDb/TMDB/episode identifiers and returns third-party extractor links.

Observed implementation patterns include:
- Site-specific search/detail scraping and outbound host-page resolution across the movie, series, and anime provider families.
- Shared extractor/link helpers and Stremio-addon stream lookup paths; these require their own source and content-rights review.
- Token/account-dependent code paths, including Showbox/Febbox-related handling and other provider-specific token/API flows.
- Cookie/session use and Cloudflare challenge helper paths in selected resolvers.
- Encoded-link decoding and chained redirects in selected site-specific resolvers.
- Torrent-oriented endpoints and magnet/torrent result handling are separately identified by the registry's three `isTorrent` entries.
- Subtitle-only entries are separately identified and should not be mixed into Mobster's video-source adapter list.

Classification outcome:
- The three torrent entries are not candidates for a general direct-stream provider port.
- The two subtitle entries need a separate subtitle-only API and licence review; they are not video providers.
- The remaining 58 entries are media-source resolvers. Their source implementations rely on third-party sites/services and link-resolution chains. The current static review does not establish content authorization, service terms, or reliable public API contracts for any of them.
- Some individual resolver bodies and their helper chains remain to be reviewed in detail. This is a first-pass classification, not a certification or claim that every function has been exhaustively audited.

Mobster decision:
- Do not port the 58 media-source resolver entries as a bundle or expose them as enabled providers.
- Do not import token scraping, account/session reuse, Cloudflare challenge solving, torrent resolution, or arbitrary third-party host extraction into the generic Mobster engine.
- A future candidate must have a documented public/authorized content source or a legitimate API/embed contract, and must pass its own implementation and runtime tests.
- Keep catalogue metadata APIs (TMDB, Cinemeta-compatible catalogues, Kitsu, Simkl) in a separate workstream. Their metadata availability does not authorize the linked media.
- No resolver code was copied; no Mobster runtime code was changed; no compile or device test was run during this review.