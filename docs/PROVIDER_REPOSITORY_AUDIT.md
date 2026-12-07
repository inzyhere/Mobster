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
