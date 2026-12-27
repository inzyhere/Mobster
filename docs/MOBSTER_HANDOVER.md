# Mobster — canonical cross-chat handover

## Video search handover, December 27, 2026

The API at `322cfea8` reuses relevant alternatives when nominated URLs
cannot be scheduled. See [production results](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#production-results-on-december-27)
for the repeat-search check, source concentration, slow startup and
remaining misses. Keep the same publisher waits and public evidence rules.

The API at `dc6b48be` includes [tutorial matching and live checks](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#tutorial-search-on-december-27).
The Hindi Python tutorial search now finds verified full courses. The
first submission returned one result and a later read returned two.
SRK interview still returned zero. Keep tracking missed searches
separately from the number of publishers in the index.

The [API release at 7be2e996](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#freeserp-response-time-on-december-27)
gives FreeSerp up to twelve seconds in the background. The guest
disclosure shipped from `efb474e0`.
[FreeSerp Global](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#public-web-search-on-december-27)
is live alongside Internet Archive and Sepia Search. Preserve the API grant
`MOBSTER_FREE_URL_DISCOVERY=freeserp` and check the live provider budget
after a new submission. Count verified results separately from discoveries.
The [Home recovery release](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#home-feed-recovery-on-december-27)
at `9811fdc5` includes the
[queue release](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#publisher-queue-release-on-december-27).
Check the current revision before deploying. Separate shutdown warnings
from active-worker deferrals. Compare useful new results with withdrawals
and track the time to the first relevant video.

The [web beta](https://search.mobster.online/) is live. Start with the
[deployment layout and checks](../web/search/README.md) and the
[current index checkpoint](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#current-checkpoint-december-27-2026).
Preserve the existing main and mobile websites. The earlier interview
control is now withdrawn. Use a current verified video for a positive
identity check and keep the withdrawn record excluded.

Release stable beta increments and improve search in parallel. Follow the
[owner decision](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#release-policy) and
[deployment record](MOBSTER_GLOBAL_SEARCH_ROADMAP.md#beta-deployment-on-december-26).
Check the live component and the latest branch before editing. Preserve
concurrent work and keep quality misses visible. An open discovery
milestone alone does not postpone production.

## Earlier project handover

Updated 2026-12-11. Read this first when continuing Mobster in a new chat. Verify the current branch HEAD before editing; this document describes the checkpoint based on 1182a409ec4f646b5ded4657471413c3e1f7adca plus the artwork-prefetch commit that introduces this file. Git history, source and test results supersede old chat claims.

## Project and rules
- Repository: inzyhere/Mobster. Working branch: feature/mobster-discovery-feed. App: Mobster (Android Kotlin/Compose, Media3, Python discovery bridge; shared Python backend, Rust search/directory, Neon PostgreSQL). Future web and iOS must reuse platform-neutral APIs and canonical identity, ranking and catalogue logic.
- User wants actual source commits, not concept images or long speculative reports; continue with meaningful implementation, preserve existing features, reuse suitable existing/open-source code and respect licences. Keep updates concise with verified commit, actual changes, blockers and next step.
- No extra paid infrastructure, no assistant APK build/compile, no GitHub Actions or storage workflows, no personal device as a search node; commits use [skip ci]. User performs Termux APK builds/device testing. Do not fabricate test results, catalogue, search results, engagement, features or availability. Provider rights and official-player limitations remain in force. No production DB change without authorized and approved administration.
- On 2026-12-12 the database owner completed production migration. Independent Neon read-only checks confirmed production and rehearsal both at 039, all 39 recorded checksums identical, no unchecked entries, three account records and three password credential records retained. Pre-migration backup remains at 019. No further migration required for current source. Never store secrets or database connection strings in handover.
- Last known production API origin: https://mobster-platform-api-3kk4.onrender.com; directory origin: https://mobster-directory-3kk4.onrender.com. FluxHub Neon project misty-sea-55751526. Production readiness, deployments and origin values need fresh verification; don't treat this as a deployment receipt. Global independent web search infrastructure remains unresolved at the free budget.

## Design requirements
- YouTube-inspired Home/Search/Shorts/Live UI using the user's five screenshots: restrained text, header logo and actions, flat tabs, full-width 16:9 thumbnails, duration, two-line title, creator metadata and actions, rounded bottom metadata surfaces, subtle artwork-derived ambient blurred light, dark/light themes. Preserve real controls and data; no dummy comments/counts.
- Functional persistent native video mini player: actual shared playback, continuing position, animated minimize/expand, swipe gestures, close and progress. Official provider embeds keep their controls/viewport requirements and cannot be treated as native hidden audio. Cross-activity continuity has limitations.
- Dedicated Mobster Music inspired by user's Apple Music/Classical screenshots: separate bottom navigation, large square artwork, ambient glow, minimalist full player, elapsed/remaining time, play/pause/previous/next, volume, queue, shuffle/repeat, download action, compact music player, actual embedded offline metadata. Music-only results, supported-source audio downloads/MP3 default, real local library. No conversion/extraction that circumvents protected or official-only playback.
- Instagram-inspired dismissible first-launch authentication flow, top-right cross, minimal descriptions, real sign-in/signup (password/passkey), legacy identity preservation. Production schema and account API deployment are ready; native login/passkey device verification remains pending.
- Search: max five history suggestions before typing, live suggestions when supported, no popular topics clutter, proper Web tab. Explicit external browser search fallback is not a native global index.

## Implemented source checkpoints (not equivalent to tested release)
- UI and music requirements: docs/MOBSTER_SCREENSHOT_REDESIGN.md. Native player, service-owned music queues and offline playback; external official-only video routes distinct.
- Shared interest-based Music feed: docs/MOBSTER_MUSIC_API.md. Native music surface, creator/topic/listening/feedback signals, stable IDs, authorized playback, recent/saved/liked, private playlists, creator browse, native title/creator search and Openverse source-page discovery. Migrations 031–034 are applied to production; runtime integration remains to be verified. External music catalogue not fully ingested/ranked; no native download grant for external rights claims. Openverse shared request quotas conservative; not load-tested. Albums, lyrics and output selection incomplete.
- Endless feed blueprint from uploaded mobster-endless-feed-architecture-blueprint.pdf: docs/MOBSTER_ENDLESS_FEED.md. Automatic pre-tail pagination on Home/Music/Live/Shorts, normal Load More removed, virtualization, duplicate guards, bounded retries, append without replacing visible rows, surface-specific artwork warm-up. Home 10 remaining, Music 10, Live 6, Shorts at least 3. Live poster/metadata only until playback; don't preload non-existent live segments. User explicitly wants Instagram/YouTube/Facebook-style fast continuous feed, predictive prefetching, scalable server APIs for Android/web/iOS.
- Native /v1/feed already uses signed keyset cursors for home/music/shorts. Android Home/Live/Shorts external discovery still uses page/lane integers in the bridge. Unified provider gateway, native live status catalogue, true cross-page ranked snapshot and shared deduplication, bounded normalized stores, cache/new-post banner, scroll restoration across navigation, next-audio warmup, Shorts decoder pool and performance measurement remain pending. See endless-feed doc for detailed boundaries.
- Older completion tracker contains dated tests/builds for older revisions only; do not extend their results to this HEAD.

## Resume sequence
1. Inspect branch HEAD and recent commits, review relevant files. Continue the endless-feed work with a shared provider-continuation API or the smallest real integration fix; keep metadata and playback ownership separate. Do not create an API that invents results or silently relabels page numbers as scalable snapshots.
2. Preserve account/session ownership, rights eligibility, bounded requests and stable scroll position. No repeated unbounded retries, no preloading all visible media.
3. Address known production and compilation blockers before declaring release ready. Production migration and backend deployment are complete. Resolve remaining integration blockers before requesting a fresh Termux build log. No new paid infrastructure.
4. After each source change, verify the branch update and update this handover or its linked docs when context changes. Don't endlessly expand scope instead of stabilizing the app.

Key docs: MOBSTER_ENDLESS_FEED.md, MOBSTER_MUSIC_API.md, MOBSTER_SCREENSHOT_REDESIGN.md, MOBSTER_COMPLETION_TRACKER.md, MOBSTER_NATIVE_AUTH.md, MOBSTER_GLOBAL_DISCOVERY_IMPLEMENTATION.md, MOBSTER_INSTANT_PLAYBACK_ENGINE.md. Current source and actual logs are authoritative.

## Latest continuation checkpoint
Native ranked feed cursors now bind to account and server feed session; older ranked cursors require refresh. Openverse uses signed expiring opaque cursor pagination on Android and the shared API. Reusable provider continuation codec and separate Neon OpenAPI contract added. Remaining: real server-side provider adapters for Home/Live/Shorts, native live rooms, ranked snapshot/dedup and player/scroll integration. See MOBSTER_ENDLESS_FEED.md for current boundaries.

## PeerTube gateway checkpoint
Neon now has an opt-in source-page-only PeerTube adapter for query-driven Home and indexed Live/upcoming candidates, signed session-scoped cursors and database-backed aggregate request ceilings. External Shorts remains unsupported (422); the provider does not establish reliable Shorts identity. No Android routing change or deployment. Next: verify upstream fields and provider quota, add other authorized adapters or native Live status catalogue, integrate bounded client fallback and cross-page dedup; see MOBSTER_ENDLESS_FEED.md and MOBSTER_FEED_API_V1.yaml.

## Shared provider registry checkpoint
PeerTube Home/Live and Openverse Music now share explicit provider dispatch, session-scoped cursor contracts and namespaced external identities at /v1/feed/providers/{provider}. Legacy Openverse endpoint remains compatible and shares the same rate-limit buckets with the new route. Next: bounded cross-page deduplication, Android adapter integration, native Live catalogue and Shorts eligibility. No deployment, new upstream or APK build. See MOBSTER_ENDLESS_FEED.md and MOBSTER_FEED_API_V1.yaml.

## Cross-page provider deduplication checkpoint
Shared PeerTube and Openverse provider routes now suppress previously returned IDs/source pages across a sequential cursor chain with bounded signed fingerprint state, no extra hosting, DB migration or upstream request. New cursors can be up to 6600 characters; old shared-gateway cursors require refresh (legacy Openverse and native cursors unchanged). Next: Android provider gateway integration, bounded fallback and cache-first state. Runtime verification pending.

## Android provider transport checkpoint
Open Music now uses the shared Openverse endpoint and typed session/cursor continuation, with initial-404-only legacy fallback and automatic tail loading. A common transport supports PeerTube Home/Live requests, but their existing playback UI is intentionally unchanged until a distinct source-page-only presentation is integrated. Next: Home/Live metadata presentation and cache-first/scroll state. No APK build, deployment or runtime verification.

## Android Home/Live gateway presentation checkpoint
Home and Live have a toolbar open-discovery entry with explicit PeerTube metadata search, virtualized automatic pagination, source-page-only opening and unverified Live state labels. Normal playable feeds remain separate. No new upstream, rollout or native Live catalogue. Next: account-scoped cache-first/scroll restoration, followed by Shorts playback pool and benchmarks. Runtime verification pending.

## Navigation restoration checkpoint
Added bounded account-scoped in-activity metadata restoration for Home, Live, Shorts and native Music For You. Home/Live use distinct discovery preference namespaces; Shorts retains populated rows across ordinary resume; Music revalidates before enabling cached actions. Scope excludes direct/unknown video URLs and does not persist playback grants. Process-death restoration, broader disk-cache migration, decoder pool and measured performance remain pending. No build or runtime verification.

## Shorts adaptive player pool checkpoint
Optional independent standby ExoPlayer for eligible next progressive MP4 Shorts on capable unmetered devices, with muted preparation, ready-only promotion, primary Media3 fallback and bounded release. Official embeds, merged/live streams remain single-path. No device/runtime verification; next: next-audio warmup and benchmark instrumentation, then stabilize/build on user device.

Standby MP4 eligibility and anti-churn guard corrected in follow-up; runtime verification remains pending.

## Music next-track warm-up checkpoint
Native catalogue queue has one near-end audio warm-up per generation, in-memory Media3 source, matching account/track/time-bound grant handoff and normal resolution fallback. External/local/shuffle/repeat-one excluded. Tests and real-device performance verification pending; next: benchmark instrumentation and stabilization.

## Local performance instrumentation checkpoint
Bounded rolling p50/p95 and counters via MobsterFeedMetrics, across main feed loads, activity cache, native playback, decoder drops, shared source bytes and heap estimates. Device measurement protocol: MOBSTER_PERFORMANCE_BENCHMARKS.md. Next: process-death-safe restoration and stabilization; actual benchmarks/build pending.

## Process-death restoration checkpoint
Added bounded private account-scoped persistent metadata snapshots and stable visible anchors for default Home, Live, Shorts and Music For You. Periodic and lifecycle checkpoints; expiry, schema and public-page/native-ID validation; old account store cleared. Fresh discovery/grant revalidation rather than persisting tokens. Next: new-content staging/banner and stabilization. Runtime verification pending.

## Staged recommendations checkpoint
Added foreground-only bounded staged discovery and explicit new-recommendation banners for default Home, Live, Shorts and Music For You. Accept appends and jumps to the new block; dismiss discards. Existing pagination cursor and active list order retained. Music probe reuses existing session (no token rotation). New means unseen candidates, not newly published content. Next: stabilize source integrations and run user-device build/benchmark verification. No APK build or runtime validation.

## Stabilization checkpoint
Fixed Shorts standby handoff/deactivation ordering, cancelled resolver registration, active standby cleanup, music preload handoff invalidation/rank collision, anchor-centered navigation windows and duplicate Home row keys. Build/device checks remain pending. Next: native Live catalogue contract and integration, plus remaining runtime validation.

## Native Live catalogue checkpoint
Migration 035 and opt-in native Live metadata feed added. Explicit scheduled/broadcasting state and fresh heartbeat are required; public eligibility and account exclusions rechecked. Shared session/keyset API, no VOD playback grant. No control-plane writer, stream delivery, Android UI, deployment or migration applied. Next: Android native-room metadata UI and trusted lifecycle/stream delivery. See MOBSTER_NATIVE_LIVE_API.md.

## Android native Live rooms checkpoint
Live toolbar Rooms entry now consumes the opt-in native Live catalogue with typed metadata-only parsing, account/session/cursor isolation, automatic tail paging, room deduplication, stale-status labels and bounded list. No native playback or grants; existing Live discovery remains separate. Migration 035 unapplied and API disabled. Next: trusted room lifecycle/status ingest and authenticated live delivery design; no build/device verification.

## Native Live lifecycle checkpoint
Added migration 036 and separately opt-in authenticated schedule/cancel/end control plus trusted server-only monotonic start/heartbeat/end reports. Owner cannot declare a live broadcast; replay cannot refresh heartbeat; terminal states cannot revive. Source-only, no real ingest service or streaming grant, no production migration/deployment. Next: implement actual verified ingest/delivery integration and creator UI only when supported. Tests added, not run.

## Native Live media-plane checkpoint
Opt-in single-room local MediaMTX 1.22.1 pilot with private RTMP/HLS/control ports, distinct credentials, observed publisher/codec/byte progression, trusted control-plane event reporting. No automatic launch, production migration, public stream grants or real media test. Next: room-scoped publisher authorization and revocable viewer manifest/segment access; actual live moderation and deployment are unresolved.

## Native Live grants checkpoint
Migration 037 and opt-in room/account/purpose-scoped publisher and signed-in viewer grants, hash-only storage, bounded expiry, rotation/revocation and trusted edge revalidation API. No media URL or public access enabled. Existing local MediaMTX pilot is unchanged; next: protected HLS edge enforcement and publisher connection lease integration. No migration/deployment/build; tests added not run.

## Protected HLS edge checkpoint
Opt-in local room-scoped HLS edge using existing trusted authorization API on every media resource; no positive decision cache, bounded playlists/segments, fixed private MediaMTX upstream, strict path/manifest rules. Tests added not run. Existing pilot and free API unchanged. Next: publisher grant enforcement/connection leases, then Android playback and actual rehearsal. No migration/deployment/build.

## Publisher guard checkpoint
Added single-room loopback MediaMTX HTTP auth, room-scoped grant admission, native RTMP expiry and periodic source UUID authorization/kick checks before heartbeat. Separate guarded Compose/config, no default rollout. Revocation not instant; failed disconnect/guard failure relies on expiry and stale heartbeat. Next: Android protected Live playback integration, then creator UI and actual nonproduction rehearsal. Tests added not run; production migration/deployment still blocked.

## Android protected Live playback checkpoint
Added opt-in fixed HTTPS media origin, dedicated foreground Media3 HLS viewer, strict same-origin/room resource validation, redirect-free OkHttp with in-memory expiring/renewed viewer credentials. Backend explicitly advertises protected_hls for a configured single room only. No disk playback cache, downloads or background playback. Tests added not run. Next: creator room management UI and nonproduction end-to-end rehearsal; migration 035–037, TLS edge and device build remain pending.

## Live studio checkpoint
Added owner-scoped dashboard API and Android Live studio schedule/manage/cancel/end, explicit publish grant rotation/revocation and secure credential display. Stable schedule UUID on retry; no fake start or camera encoder. Existing control flags, migrations and media host remain prerequisites. Next: interest-based native Live ranking/feedback contract, then live chat and rehearsal. No APK build, test execution, migration or manual deployment.

## Native Live ranking checkpoint
Live room discovery now shares existing bounded native ranking profile hydration and recommendation engine. Genuine video interests/follows transfer in memory only; SQL eligibility and raw creation-key pagination are retained, ranked pages preserve candidate coverage. No fabricated Live engagement or global snapshot claim. Tests added not run. Next: Live chat and actual end-to-end rehearsal; production activation remains pending.

## Native Live chat checkpoint
Added migration 038, owner/room/account-isolated moderated chat, bounded snapshot polling, spam budgets, pending-only submission, audited approval/removal, Android foreground chat UI. No auto-approval, WebSocket service, moderator UI or retention cleanup. Next: moderation workflow UI and integration verification before adding camera encoder. No production migration, build or deployment; tests added not run.

## Live chat moderation checkpoint
Added content-moderator-only cross-room Live chat queue and audited review API, integrated into existing Android Me > Moderation dashboard. Prioritize eligible active rooms, stale/ineligible pending messages removal-only, foreground refresh, explicit confirmation and role rechecks. No auto approval or new migration. Next: private Live chat reports and bounded retention policy, then nonproduction media rehearsal and encoder decision. Tests added not run; no APK build or deployment.

## Live chat reports/retention checkpoint
Added migration 039, private deduplicated reports, independent moderation with audited removal/dismissal, Android report UI and Me > Moderation > Live chat reports. Optional existing-worker bounded 30-day chat retention cleanup; disabled by default, includes report/review cascades and requires policy approval. No DB migration, deletion, worker deployment, APK build or tests run. Next: integration rehearsal/readiness and native camera broadcasting feasibility.

## Native camera checkpoint
Live Studio local CameraX 1.4.2 preview, permission/start controls, front/rear camera, owner/lifecycle-bound release; no microphone or data upload. RootEncoder 2.6.7 TLS hostname verification not established; secure actual publisher transport remains blocked pending audited implementation and nonproduction RTMPS media edge. See MOBSTER_NATIVE_CAMERA.md. Next: secure transport selection/implementation, then actual end-to-end rehearsal. No APK build, migration or deployment.

## Secure encoder checkpoint
Guarded MediaMTX RTMPS-only local configuration and TLS-source kick handling added. RootEncoder 2.8.2 pinned source hardening recipe addresses default-disabled hostname verification and reviewed RTMP command logs; source not built/audited end to end, no Android encoder wired. Next: verified hardened artifact and actual H.264/AAC capture/transport integration in nonproduction. No migration/deployment/build/tests run.

## Experimental native publisher checkpoint
Source-only optional debug Android encoder adapter and room-specific backend native_camera grant gate. Default APK unchanged with stub; local custom-version encoder artifacts required, release blocked. Start/stop and foreground permission/lease controls; local stop is not immediate remote revocation. No artifact built, tests run, actual stream or deployment. Next: resolve integration blockers with authorized nonproduction rehearsal, not public rollout.

## Live integration checkpoint
Fixed owner-control/ingest rate bucket collision; added exact-credential grant revocation and explicit camera Stop integration. Added read-only, secret-redacted nonproduction rehearsal preflight (configuration and optional migration checksum inspection), no automatic database writes. See MOBSTER_LIVE_REHEARSAL.md. No production migration, test execution, media host, encoder build or APK build. Next: authorized nonproduction rehearsal prerequisites; public activation blocked.

## Native Live authorization isolation checkpoint
Publisher and viewer edge authorization now use separate purpose-bound endpoints and rate scopes, with legacy compatibility. HLS edge and guard switched to their typed routes; backend must update first. WSGI regression tests added, not run. No migration, APK build or explicit deployment. Actual media/encoder rehearsal and production prerequisites remain unresolved.

## Viewer playback continuity checkpoint
Added exact viewer lease renewal (no token rotation during active HLS requests), room/account/eligibility rechecks, 120-second renewable lease with 30-minute absolute credential cap. Android renews the same token, stops at cap or failure, and requires explicit reconnect. Source-only; no runtime tests, migration, APK build or deployment. Actual Live media/encoder rehearsal remains blocked on authorized infrastructure and migration readiness.

## Viewer capability consistency checkpoint
One shared rollout gate for Live discovery viewerAccess, issue, renew and edge checks; Watch hidden unless explicitly supported by backend and configured client. Disabling playback denies further protected media requests even on unexpired grants. Metadata contract unchanged otherwise. No schema changes, no build/tests/explicit deployment. Stop adding speculative Live features until authorized end-to-end rehearsal: database readiness, TLS media host and hardened encoder remain hard blockers.


## Production rollout — 2026-12-12
Production schema 039 verified as above. Render deploy of eda47621 failed on a stray quote in test_live_hls_edge.py line 21 (345 tests discovered, one import error, three skipped). Corrected test syntax without disabling checks or changing live rollout flags. Automatic Render deploy expected after commit; verify receipt and public health independently. No APK build or production DB writes by this change.

## Production Android account wiring — 2026-12-12
Render deploy 071ab94 live; 348 tests discovered, 345 passed, 3 skipped. Owner provided /ready response with all four dependencies true after setting storage keys. Production aggregate native identity diagnostics returned zero profile mismatches, legacy password copies and missing password/passkey/Firebase identities. Canonical Gradle properties now supply the verified public production account/feed API origin by default; explicit Gradle overrides remain supported, no secrets committed. Search origin deliberately unset: deployed Rust directory serves peer advertisements, not /v1/search, and Python gateway requires a co-located search node which is absent on Render. Do not point Android search at these incompatible endpoints or claim global search works. No APK compilation, actual login, feed response or passkey round trip verified. Native Live publishing remains disabled pending media infrastructure.

## Search UI and provider checkpoint — 2026-12-12
Search tabs now selectable before initial submission; typed suggestions use real recent queries and bounded screen-local titles by tab, including playlist titles in All and word-prefix matches. Remote Web suggestions remain conditional on an explicitly configured first-party search origin. Shorts visible results now require the existing Shorts classifier as well as non-live status. Web pagination respects the API page ceiling. Google Custom Search JSON API is closed to new customers and existing customers must transition by 2027-01-01 (https://developers.google.com/custom-search/v1/overview). No replacement provider enabled or paid service added; no independent global web results claim. Existing explicit external-browser fallback retained. Android compile/device tests pending; no production DB changes.

## Unified native Music search — 2026-12-12
The main Music search tab now independently queries the existing production native audio catalogue through MobsterMusicFeedApi.page(search:query), retains account/query-scoped bounded results and cursor, and opens native tracks in the dedicated audio activity with the native queue contract. External music discovery remains separate and eligible-source-only; native downloads are intentionally not advertised because an authorized native offline flow is not yet wired. Native pagination/retry is independent of external discovery. No new provider, database write, APK compile or verified playback claim. Actual device build and API responses remain to be tested.

## Main Music search lookahead checkpoint — 2026-12-12
Native catalogue search now automatically requests its next opaque cursor when the viewport approaches the native section boundary (10 rows), independently of the external-provider tail. Removes the normal More Mobster tracks button; errors keep explicit retry. Three consecutive no-growth pages pause automatic requests; repeated cursors and the existing 300-track cap stop continuation. Mobster can be selected explicitly in provider filters. Added pure lookahead regression test source; Android compilation, execution and device behavior remain unverified. Native offline download entitlement and transfer flow remain pending; no streaming grant is reused as a download grant. No migration, manual deployment, APK build or workflow initiated.

## Native offline audio grant checkpoint — 2026-12-12
Added distinct owner-only native audio attachment grant with publication/immutable-object gates, authenticated uploader ownership, MIME/hash metadata and dedicated rate scope. No listener entitlement inferred from playback rights. Next: account-bound stable-ID worker integration using fresh grants, hash verification and existing download manager/library; explicit listener rights model before broader rollout. Tests added, not executed; no migration, manual deployment or APK build.

## Android native offline transfer checkpoint
Native uploader audio actions in Music feed, Music search and dedicated player enqueue the existing DownloadWorker with account and stable content identity. Fresh attachment grant at execution; direct HTTPS, no redirects, bounded transfer and SHA-256 validation before existing publication. Existing progress/notifications, pause/cancel/retry, destination and offline media scanning reused. Pause/retry restarts native transfer from zero, no range-resume claim. Native downloads remain uploader-only; downloaded files are device-local and visible to the device library, not account DRM. Tests/build/device checks and deployed backend grant still require verification.

## Listener offline rights checkpoint
Migration 040 and opt-in rights request/review/revoke API now implement explicit uploader attestation, independent moderator approval, latest declaration and immutable hash binding, and current permission enforcement at attachment issuance. Owner path remains unchanged with feature flag off. Android listener capability and creator/reviewer UI still pending, no migration or deployment; tests added not run. Commit intentionally skips Render and GitHub CI. Next: integrate policy UI and server-confirmed eligibility into native Music client, then coordinate migration/readiness verification.

## Native listener download capability checkpoint
Bounded server eligibility lookup integrated into music feed/search and collections; player rechecks the single-track eligibility API. Android actions require account-scoped server eligibility and enqueue recheck; worker still obtains separate fresh grant. No direct URLs or offline rights cached as entitlement. Listener flag remains disabled, migration 040 unapplied. Creator request/revoke and independent reviewer UI, transfer resume and runtime tests remain pending. No manual deployment or build.

## Native resumable audio checkpoint
Implemented account/content/hash-bound partial-file checkpoints, fresh grant per retry, strict HTTP range validation, clean fallback on ignored/unsatisfiable ranges, full SHA-256 before publication, and reuse of verified bytes after publication interruption. Cancellation/denial clear partials; WorkManager automatic retry no longer writes a native pause marker. Pure range regression tests added, not executed. Migration 040 and listener rollout still staged; creator/moderator UI and actual provider/device verification remain pending. No manual deployment or APK build.

## Music offline rights management checkpoint
Owner policy read endpoint, My uploads request/status/revoke dialog, existing moderation rights queue approval/rejection, evidence/hash review and server feature discovery added. Migration 040 and listener feature flag remain staged. No manual deployment, build or runtime verification. Next: close remaining native Music validation and resume unified endless-feed/provider work; do not claim listener rollout until migration and actual tests.

## Unified feed stabilization checkpoint
Fixed Home/Live actual-growth accounting, canonical YouTube dedup, auxiliary lane cursor ownership, Shorts page-cache/enrichment bottleneck, foreground delayed retries, and bounded no-growth continuation on native Music/Live and open video. Existing engine, provider contracts, no autoplay change. Next: provider fan-out and cursor integration without source-page/stream conflation; global web provider remains unconfigured. No build, migration or deployment; tests unexecuted.

## Independent provider continuation checkpoint
Home/external Live/Shorts now consume independent local provider positions, bounded in-flight reuse, rotated admission, and fresh-generation in-memory continuation. No new backend deployment or provider; global ranker remains shared. Legacy search/music provider calls unchanged. Regression source added (not executed); next integrate backend provider aggregation and external search continuation. No build/migration/deploy.

## Backend provider batch checkpoint
Added opt-in platform-independent provider batch endpoint, bounded parallel metadata aggregation and independent existing signed continuations; shared rate limits per lane and partial failure isolation. Home/Live PeerTube and Music Openverse are the only registered lanes; no fabricated Shorts provider or native playback grant. Client migration and runtime verification pending; flag off by default, no new migration. Next connect external provider panels to batch contract and preserve independent continuation/retry. No build or manual deployment.

## Android provider batch integration checkpoint
Typed reusable multi-lane transport, independent continuation validation and explicit opt-in compatibility fallback; existing Open Music and Home/Live source discovery panels now request single lanes through the batch API where enabled. Failed page retries preserve existing rows/cursor; no unauthorized or rate-limit fallback. Combined multi-provider rendering and backend personalized native/external merge remain pending. Flag off; no deployment or build, tests unexecuted.

## Provider ranking integration checkpoint
Reused shared backend recommendation engine for individual and merged provider batch ordering, with existing signed-in interaction profile hydration and guest baseline. All continuation and partial-result boundaries preserved; no external playback rights or native engagement minted. Existing single-lane Android panels receive reordered results, combined rendering remains next. Default-off batch and migration 040 staged; no build/tests/deploy.

## Combined discovery UI checkpoint
Home public-discovery dialog adds an explicit All sources view of native music plus ranked PeerTube Home/Live and Openverse Music lanes. Preserves native playback queue and external source-only policy; independent cursors/retries/cooldowns and append-only ordering. Existing PeerTube-only mode remains; no additional upstream requests during ordinary Home scrolling. Main Home catalogue playback and joint backend native/external scoring remain separate. Regression sources added; not compiled or run. No migration or deployment. Next: native/external server ranking contract and primary feed integration where rights/availability allow, then global web provider.

## Joint native/external initial ranking checkpoint
Combined discovery's initial page now optionally includes eligible native Music with external providers in one shared ranking call, validated order references and preserved native feed session. Subsequent independent pages and fallback preserved. No primary Home migration yet. Next focus on release blockers and global search provider, avoid additional unrelated scope. No build/deploy/migration; regression source added only.

## Primary feed integration checkpoint
Staged Home/Live/Music primary-list supplemental ranked provider shelves with coarse-interest retrieval, source-only actions and strict single-attempt bounds. Existing player and feed indices preserved; combined discovery remains full independent pagination; no native Home/Live playback migration or new upstream provider. Both batch and primary flags default off. Next: global search provider, release blockers, then user-authorized APK build; freeze new feature scope. Tests added unexecuted; no deployment or build.

## Global web search checkpoint
Existing /v1/search gateway supports optional server-only Tavily basic web listings, daily shared quota, default Android platform origin, automatic local pagination and local-only suggestions. Google Custom Search retirement makes it unsuitable for a new rollout; no paid service enabled. See docs/MOBSTER_GLOBAL_WEB_SEARCH.md for key/flag and smoke test steps. Key, backend deployment, live result quality, local index availability and regression/build verification pending. Next release blockers, migration/deployment, then APK build via OpenCode; scope frozen.

## Release gate checkpoint
Neon read-only inspection confirmed schema 039 and three accounts; migration 040 pending. Fixed native audio partial cleanup after publication/cancellation, stale paused task admission, nullable affinity and invalid policy action. Release search check fails on empty results. No build or deployment yet. Apply 040 through existing checksummed runner only after backend tests and checksum validation. Search requires server-only free Tavily key; keep feature flags staged pending verified rollout.
