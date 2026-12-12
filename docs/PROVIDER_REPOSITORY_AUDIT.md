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
## Catalogue API terms and integration review (2026-12-08)

### TMDB
- CSX's CineTmdb implementation uses TMDB v3 endpoints and reads its API key from that project's BuildConfig. Mobster must not reuse that project's credential.
- TMDB's current official FAQ says API use is free for non-commercial purposes with required attribution, while commercial projects must contact TMDB for a commercial licence. TMDB describes a project as commercial when its primary purpose is to create revenue for its owner.
- Decision: do not ship TMDB-backed catalogue functionality in Mobster until the project's commercial/non-commercial status is settled and the appropriate API permission/credential is obtained. If approved, use Mobster-owned credentials and required TMDB branding/attribution. Do not commit secrets to source control.
- Official references: https://developer.themoviedb.org/docs/faq and https://developer.themoviedb.org/docs/authentication-application

### Cinemeta / Stremio metadata protocol
- Stremio's official add-on documentation describes a protocol for metadata, catalogues, streams, and subtitles. Its documentation identifies Cinemeta as the official Stremio metadata add-on and documents the metadata endpoint/protocol.
- The reviewed public documentation establishes the protocol shape, but this audit did not find a clear standalone licence or terms grant specifically authorizing a third-party commercial app to depend on Cinemeta's hosted endpoint and re-present its metadata/images.
- Decision: technically plausible as a metadata-only adapter, but not approved for production until endpoint stability, data/image attribution, and permitted third-party/commercial use are confirmed. Never treat Cinemeta metadata as a stream source.
- Official references: https://github.com/Stremio/stremio-addons/blob/master/docs/tutorial/using-cinemeta.md and https://stremio.github.io/stremio-addon-sdk/protocol.html

### Kitsu anime catalogue (kitsu.io)
- Important naming distinction: the anime discovery service at https://kitsu.io/api/edge is separate from the CGWire production-management product also named Kitsu. The CGWire API documentation found in an earlier search is not relevant to CSX's anime catalogue integration.
- The anime Kitsu JSON:API documentation describes public GET endpoints, text filtering, pagination (normally 10 records, maximum 20), and OAuth for user-specific actions. It identifies the documentation as Apache-2.0 licensed and links the service Terms of Service.
- Decision: best current metadata candidate for an isolated anime catalogue adapter. Before shipping, review Kitsu's linked Terms of Service and branding/attribution guidance, implement only public catalogue GET operations, respect mature-content visibility rules, pagination and rate limits, and do not copy CSX's Kitsu/Stremio proxy endpoints or user credentials.
- Official references: https://hummingbird-me.github.io/api-docs/ and https://kitsu.io/api/edge

### Simkl
- Current Simkl documentation distinguishes public catalogue lookups (no per-user token) from user-data operations (per-user OAuth access token). Its new AUTH V2 supports PKCE for mobile clients.
- Simkl's current API rules require a visible Simkl brand mark and item-level deep link wherever Simkl data is shown. Trending sections must identify Simkl in the section title.
- Simkl says tracker apps that already sync with another tracker may use its API only if they also offer Simkl login and sync. It also says a media app using Simkl catalogue data without offering Simkl sync should contact Simkl first. Simkl API use is free for non-commercial apps and commercial apps below USD 150/month; at or above that revenue threshold, a commercial licence is required.
- Decision: do not use Simkl as a generic metadata provider for Mobster without written/explicit confirmation from Simkl or a product decision to implement its login and sync integration. If later approved, use AUTH V2 + PKCE, never embed a client secret in the Android app, obey rate limits, and provide required branded item-level links.
- Official references: https://api.simkl.org/authentication, https://api.simkl.org/guides/search, https://api.simkl.org/api-rules, and https://api.simkl.org/resources/rate-limits

### Metadata workstream decision
- Kitsu anime public catalogue reads are the only current first-choice candidate for a limited metadata-only prototype, pending Terms of Service and attribution review.
- TMDB is gated on Mobster's commercial-use classification and a suitable licence/credential.
- Cinemeta is gated on explicit confirmation of permitted third-party endpoint use and data/image attribution.
- Simkl is gated on Simkl's approval for the intended Mobster use or a deliberate Simkl login/sync product integration.
- No metadata adapter has been implemented yet. This section records a source/terms review only; it is not a runtime availability test or legal opinion.
### Kitsu terms verification caveat
- The linked Kitsu Terms of Service page currently renders a JavaScript-only shell in the available review, so its substantive clauses could not be verified in this audit.
- The Apache-2.0 label on the Kitsu API documentation site must not be interpreted as an Apache licence for Kitsu's underlying catalogue data, artwork, or API service.
- Therefore the Kitsu anime API is a technical candidate only, not yet approved for production use. Do not ship it until the service Terms of Service and any data/image attribution requirements can be reviewed through an accessible authoritative copy or confirmed directly with Kitsu.
- CSX uses a Kitsu/Stremio-hosted catalogue endpoint; Mobster's possible direct integration with the first-party kitsu.io JSON:API would be a new implementation, not a port of CSX's Stremio proxy.

### CineStream resolver review — dispatch, sessions, and first resolver batch (2026-12-08)

A deeper line-by-line review of the opening portion of `CineStreamExtractors.kt`, together with the module's `Extractors.kt` and provider entry point, found the following:

- `invokeAllSources` and `invokeAllAnimeSources` dispatch work through the configured CineStream provider order. Dynamic Stremio add-ons are separately converted into executable actions.
- Stremio add-ons are user-configurable and are dispatched by declared type into stream, torrent, or subtitle handling. This is not a curated list of Mobster-approved public sources. A Mobster implementation must not inherit arbitrary add-on URL execution or treat a user-configured add-on as trusted.
- The shared `cfGet`/`cfPost` helpers retry 403/503 responses using CloudStream's CloudflareKiller and saved/WebView cookies. This is access-challenge handling, not ordinary public API networking. Do not port it into Mobster.
- The Showbox path reads a user-stored token and uses it in downstream requests. The inspected code also writes that token into debug logs. This is a sensitive-credential logging risk in the source project and is an explicit reason not to reuse this implementation.
- The Showbox path resolves media through a separate account/token-dependent service flow. It is not a public catalogue API and is not suitable for a generic public-source adapter.
- The inspected Akwam path performs title/year search, checks the returned IMDb identifier, then follows multiple site-specific download pages before producing a media link. This is a third-party site scraper/link chain, not a documented public media API. No content authorization or service permission was established.
- The separate `Extractors.kt` contains CloudStream-specific host extractors and service-specific request/token logic (the inspected opening section includes a Gofile API account-token flow). These helpers are tightly coupled to CloudStream and individual host behavior; they are not drop-in Mobster adapters.

#### Batch decision

- Reject the dynamic Stremio torrent/subtitle execution bundle for the current Mobster provider integration. A future Stremio metadata or official embed integration would require a separately defined, constrained contract and source-by-source approval.
- Reject Cloudflare challenge solving, WebView-cookie reuse, and account/token-dependent resolver flows.
- Reject site-specific scrape-and-follow download chains absent clear authorization and a stable documented API contract.
- Treat credential exposure in source logging as a security finding; Mobster must never log access tokens, cookies, authorization headers, or full credential-bearing request/response objects.
- No code from this batch was copied. No Mobster runtime code was changed, compiled, or device-tested by this review.

This is a bounded static review of the inspected source ranges, not an exhaustive audit of every resolver function or a runtime test.


### CineStream resolver review — second resolver batch (2026-12-08)

The next inspected range of `CineStreamExtractors.kt` covers Levidia, Castle, Rtally, configurable Stremio stream lookups, Videasy, Hexa, and Vidlink.

- **Levidia:** performs site-specific title/year/episode scraping, reads a PHP session cookie and a page-derived challenge value, then follows embed redirects into host extractors. This is a session/challenge-dependent scraper, not a documented public API.
- **Castle:** calls a third-party film service's private-looking app endpoints, fetches a security key, sends a hard-coded package/channel/client profile and an APK signing-key value, then requests video URLs and subtitles. The reviewed code does not establish that Mobster is an authorized client of this service or that the media is licensed for this use. Do not reproduce its app-identity/signature emulation or private endpoint flow.
- **Rtally:** scrapes a title-derived page and extracts source URLs for several third-party file-hosting/player services, then delegates to host extractors. This is an aggregator/link-scraping chain, not a public video API.
- **Stremio stream lookup:** accepts configured add-on URLs, requests stream manifests by IMDb/episode identifiers, and returns arbitrary URLs plus add-on-supplied headers/subtitles. Add-on configuration is not evidence of source authorization. Do not import arbitrary add-on execution into the general Mobster provider registry.
- **Videasy:** calls a player service, obtains a seed, requests encoded source payloads from multiple named backends, and sends those payloads to a separate decryption service. This is a third-party player/resolver chain, not a documented public media API.
- **Hexa:** generates a request key, obtains a capability token from a separate service, calls a third-party endpoint, and sends encrypted response data to a decryption service. The source logs token and response payload data. This is not an appropriate public adapter contract; do not port token/decryption orchestration or credential-bearing logs.
- **Vidlink:** obtains encoded data through a separate decryption endpoint and uses it to call a player API for episode stream URLs. This is another coupled third-party resolver chain, not a general public API.

#### Batch decision

None of these implementations qualifies for Mobster integration on the evidence reviewed. The recurring patterns are site scraping, private/player endpoints, app-identity emulation, arbitrary add-on URL execution, third-party host extraction, and remote token/decryption services. The presence of a returned HLS/MP4 URL does not establish permission to access or redistribute the underlying content.

Do not port:
- session/challenge scraping or embed redirect chains;
- private app/player endpoints or app-signature emulation;
- arbitrary Stremio add-on URL execution as a trusted provider;
- third-party host extractors and source aggregators;
- remote token/decryption workflows or their credential logging.

No resolver code was copied. No Mobster runtime code was changed, compiled, or device-tested. This remains a bounded static review of the inspected source range, not an exhaustive audit of the remaining resolver functions.


### CineStream resolver review — third resolver batch (2026-12-08)

Static inspection of the next resolver range in `CineStreamExtractors.kt` covers ToonStream, Stremio subtitle endpoints, Asiaflix, Allmovieland, Hindmoviez, and OneTouchTV.

- **ToonStream:** derives movie/episode URLs from a title slug, scrapes iframe elements, then passes nested iframe URLs to CloudStream's host extractor chain. This is site-specific page scraping and third-party host resolution, not a documented public media API.
- **Stremio subtitle endpoints:** queries two fixed third-party Stremio subtitle add-ons and returns their subtitle URLs. These are subtitle-only integrations, not video-source adapters. The inspected code does not establish the add-ons' data-use terms, attribution requirements, or reliability for a third-party app. Keep subtitle discovery separate from video providers and do not assume Stremio's protocol documentation grants rights to every add-on's content.
- **Asiaflix:** calls a drama search endpoint with a web-client marker header, matches a title, then scrapes an episode page's embedded application state to extract stream URLs and dispatches them to host extractors. Although it exposes JSON at one step, the inspected code does not provide a public API contract or establish Mobster's authorization to consume the resulting media.
- **Allmovieland:** downloads a remote player script to discover a changing stream host, scrapes playlist state and a CSRF value, then calls host-specific playlist endpoints to obtain HLS URLs. This is a coupled player implementation and dynamic-host extraction chain, not a documented public streaming API.
- **Hindmoviez:** scrapes search/detail/download pages, extracts encoded share identifiers, calls provider-specific signing logic, and delegates to a further link-resolution helper. This is a site-specific download-link chain, not a public API.
- **OneTouchTV:** sends encrypted search and playback responses to a separate multi-decryption service, then parses the returned catalogue and source data. This is a third-party private/player protocol with remote decryption dependency; no authorization or stable public contract for Mobster was established.

#### Batch decision

None of the inspected implementations is approved for Mobster integration on the available evidence. In particular:
- Do not port iframe scraping, dynamic player-host discovery, CSRF/session-based playlist extraction, share-link signing, or remote decryption chains.
- Do not add third-party subtitle add-ons to the video provider registry. A future subtitle feature needs its own source-by-source terms, attribution, privacy, and safety review.
- Treat an endpoint returning JSON as an implementation detail, not proof that it is a documented public API or that its media is authorized for Mobster.
- No resolver code was copied. No Mobster runtime code was changed, compiled, or device-tested. This is a bounded static review of the inspected range, not a complete audit of all remaining resolver functions.


## Kitsu anime catalogue integration (2026-12-09)

The CineStream source review identified Kitsu as a separate metadata/catalogue path. The live public manifest at `https://anime-kitsu.strem.fun/manifest.json` was inspected on 2026-12-09:

- Add-on ID: `community.anime.kitsu`, version `0.0.10`.
- Declares `catalog`, `meta`, and `subtitles` resources.
- Declares anime catalogue entries including trending, airing, popular, rating and search.
- Does **not** declare a `stream` resource. It is not a playback provider.
- Mobster now registers it only as a built-in metadata catalogue for Anime. Cinemeta remains the metadata source for Movies and Series.
- Mobster does not execute or import CloudStream `.cs3` code, and the playback-source allowlist remains empty.
- This is a dependency on an unofficial third-party Stremio catalogue endpoint. Manifest availability is not a guarantee of uptime, completeness, or ownership of every metadata field. Keep it isolated and removable if the endpoint becomes unreliable.

Implementation commit: `3680bb6e29a8eaf367a4ba111a5e3677560276bc`.

No CSX movie-site scraper, external media-host resolver, torrent source, Cloudflare challenge handler, or account/token-dependent resolver was ported. Those remain excluded pending lawful source authorization and separate review.
