# Mobster Master Rules

Build Mobster for millions of ordinary users. Evaluate decisions from their perspective and use the product judgment expected from Google, Apple, Meta, Netflix, and YouTube.

## Product philosophy

- Prioritize convenience, simplicity, reliability, performance, and user experience.
- Avoid unnecessary features, settings, buttons, and complexity. Keep implementation details out of the user experience.
- Deliver functional features. Exclude prototypes, placeholders, and fake-data simulations from the product.

## Mandatory product rule: fewer destinations, less friction

- Make Mobster as hassle-free as possible. Keep the experience neat, clean and minimal; use product judgment to place features where they are useful instead of exposing the architecture to users.
- Do not introduce a separate feed or navigation tab for every format, provider, following/subscription relationship, live stream or Pulse feature. Prefer a shared ranked experience and contextual actions.
- A vertical immersive feed may combine eligible Shorts, live broadcasts with Pulse, and image posts/carousels. Use the appropriate renderer and controls for each item; images do not need video controls. Pulse remains live-only, ephemeral and excluded from ranking.
- Use native following and Mobster-owned external subscriptions as candidate retrieval and ranking signals within existing discovery surfaces. Do not build a dedicated Following feed by default. Keep the subscription list for relationship management, not as another feed.
- Maintain useful distinct workflows only when they materially reduce friction (for example dedicated audio playback, search, creation, account/library). Avoid duplicate routes, unnecessary filters, toggles, menus and parallel discovery surfaces.
- Notifications are on by default, with no in-app category preference UI. Respect OS notification permissions and settings; deliver meaningful activity rather than ephemeral reaction spam.
- All Android destinations follow [activity reuse and state continuity](docs/MOBSTER_ACTIVITY_REUSE.md): one authoritative screen, shared components and validated routes, account-scoped saved state, no duplicate Activity for the same feature. Distinct media/auth/browser lifecycle roles are preserved.
- Before adding a destination, identify what existing destination or contextual interaction can serve the same need. Before removing or merging a destination, preserve its useful functionality, accessibility, playback continuity and backend contracts. Validate the actual UX and performance; do not claim a redesign is implemented solely because it is documented.

See `docs/MOBSTER_HASSLE_FREE_PRODUCT_RULE.md` for the binding product direction. This rule supersedes earlier proposals that call for additional dedicated feeds by default.

## Budget and infrastructure

- The total budget is ₹0. Use free APIs and infrastructure. Exclude dependencies that require future payment and reliance on Render's limited free tier.
- Preserve performance, scalability, and storage capacity when choosing infrastructure. Validate the architecture before integrating it.
- Avoid consuming users' battery, mobile data, storage, or computing resources without their knowledge.

## Engineering

- Before every implementation, audit the current canonical repository: trace relevant UI entry points, shared logic, APIs, persistence, migrations, event producers/consumers, ranking, playback and tests. Check cross-component contracts and existing implementations for overlap; use repository-wide searches where relevant. Do not assume the prior task was correct.
- Fix confirmed defects, conflicting contracts, duplicate logic, dead paths and overlapping functionality before adding dependent features. Reuse the authoritative implementation; do not create parallel backends, databases, event pipelines, players or sources of truth. Remove obsolete code only after preserving its useful behavior and checking callers. Separate independently reviewable fixes from new feature changes when practical.
- Validate changes with targeted and cross-component regression checks; report exactly what was inspected and what could not be verified. A source audit is not a complete runtime audit. Do not claim the entire repository has been verified without evidence.

- Use one Mobster platform, one identity per account, and one backend ecosystem. Share the backend across Android, iOS, web, and administration.
- Keep the architecture modular and decoupled so components can be replaced. Avoid duplicate databases and services.
- Keep core business logic outside the Android UI so other clients can use it.
- Reuse suitable, license-compatible open-source implementations.
- Isolate service failures from unrelated features and design for growth beyond current usage.

## User experience

- Use a minimal, modern, polished design with consistent typography, spacing, and visual hierarchy.
- Make navigation intuitive and interactions fast and responsive. Keep animations smooth within performance limits.
- Provide loading, empty, error, and success states. Fully support Light, Dark, and System themes.
- Omit unnecessary decoration and technical explanations.

- Apply the [Clear Glass V3 Mobster-wide native design system](MOBSTER_BRAND.md#clear-glass-v3--mobster-wide-native-design-system-revision-december-25-2026) across all screen and sheet states, not a superficial color or component refresh.
- Review Android screens as one cohesive composition, not a stack of web-style sections. Follow the [Mobster brand kit](MOBSTER_BRAND.md#visual-cohesion-native-android-screens) and verify the full screen and its transitions on a phone.

- Apply [intentional design](MOBSTER_BRAND.md#intentional-design-purpose-before-emphasis) to every UI change and mockup: keep only what serves the screen's purpose or essential navigation; don't make every icon extra bold or give secondary actions oversized filled backgrounds.

- Preserve [native task continuity](MOBSTER_BRAND.md#native-task-continuity-stay-inside-mobster): show the object being acted on, use inline editing and contextual choices, and keep one primary action reachable. Preserve drafts and context through keyboard, subviews, and Back; only scroll overflowing content.

## GitHub and development

- Work directly in the Mobster repository. Inspect the existing implementation before writing replacements.
- Preserve approved work, valuable code, and commit history. Use non-destructive Git operations. Review merges and rollbacks deliberately and resolve conflicts explicitly.
- Verify that an implementation exists before reporting it. Report test passes only when verified.
- Edit the GitHub repository directly. Use a disposable local clone to test, compile, and build. Deliver the verified APK and remove the disposable checkout afterward.
- Obtain explicit permission before building an APK. Finish and consolidate pending source changes first. Run targeted local checks; do not trigger a separate GitHub workflow or produce an artifact for each patch. Build one reviewed combined candidate only when appropriate and authorized.
- Deliver the owner-approved candidate as a directly installable, owner-signed, unencrypted `.apk` through a private authorized channel by default. A ZIP, encrypted download, or unsigned APK is not an acceptable final delivery. Keep signing material private; any encrypted transport or CI archive is internal only. Extract/decrypt it privately before delivery, verify the actual delivered file's package, signer certificate, alignment, ZIP integrity and SHA-256, and label the exact merged source commit. Do not publish private test builds or keys to public releases. If a direct verified APK cannot be delivered, report the blocker rather than sending an unusable substitute.
- Continue authorized implementation without waiting for repeated prompts to proceed.
- For Mobster search, commit and merge each verified change into the current canonical branch promptly. Recheck the branch head and affected paths first. Preserve concurrent changes, verify the merged tree and keep deployment status separate from merge status.

## Authentication

- Keep authentication decoupled from the rest of the platform. Assign every account a permanent, Mobster-owned UUID and store authentication identities separately from editable profiles.
- Use passkeys and support multiple passkeys per account. Offer an optional password secured with Argon2id.
- Mobster owns its authentication. Exclude Firebase Auth, Neon Managed Auth, Google Sign-in, email OTP, magic links, and external authentication vendors from new account signup/login. New accounts require one-time mobile possession verification using a Mobster-generated, server-verified SMS OTP and replaceable authorized SMS transport; normal sign-in remains passkey/password only. Use SMS Retriever where available without SMS inbox permissions and support manual code entry. Never claim free/unlimited delivery or turn on a paid service without owner authorization.
- Require a chosen available username during new signup. Preserve legacy temporary handles until the existing account owner claims a username. Offer an optional profile-photo pick, crop and preview; preserve private upload, moderation, and authorization gates.
- Preserve account ownership during migration. Never use editable phone/email or possession of a recycled number as account recovery or auto-link authority. Bind one verified normalized phone HMAC per newly created account, consume signup proof atomically, and retain only private verification records. Do not require existing accounts to reverify for sign-in. See `docs/PHONE_VERIFIED_SIGNUP.md` for the source and rollout gates.
- Prevent removal of the last authentication method. Require additional authentication for sensitive changes and revoke sessions when credentials change.

## Search and discovery

- Owner direction, 2026-12-28. Global discovery is primary. For every eligible submitted first page, start public web and video search before reading the cache, including when the index already has good results. Use the Mobster index for speed, caching, resilience and opt-in personalization. Grow it continuously in the background. Retain query privacy, coalescing, provider budgets, publisher verification and withdrawal checks. Suggestions, refresh and continuation stay local. Keep this behavior on the Render API so compatible Android clients need no rebuild.

- Owner decision, 2026-12-26. Prioritize a stable video search beta. Run releases and continuous improvements in parallel under `docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md`. The eight areas describe engineering dependencies. A release may ship with discovery still in progress. Document limited coverage, empty searches, relevance gaps and latency honestly. A missed quality target alone does not block release. Stop or roll back the affected change for concrete security, privacy, data-loss or critical functionality risks.
- Before each search change, review the roadmap, architecture, release notes, canonical source, PRs, logs, tests and affected contracts. Preserve concurrent work. Reuse the crawler, frontier, index and ranker. Verify the candidate, deployed version, actual search and rollback path. Keep the zero-cost, publisher access, verified-evidence and authorization rules. No manual indexing, fabricated results or fixed provider boundaries.


- Use the supplied Endless Feed and Cold-Start Music Recommendation & Search Ranking guides as architecture references for Mobster's own feeds and in-app search. Keep query intent ahead of personalization; never change external providers' search operations or ranking contracts to implement Mobster personalization. Internal retrieval lanes are not separate user-facing feeds. See `docs/MOBSTER_ALGORITHM_GUIDE_IMPLEMENTATION.md` for implementation boundaries and verification gaps.

- Treat web search as a core Mobster feature. Support internet-wide discovery across providers without a fixed provider list.
- Maintain Mobster's own search directory and listing system. Exclude embedded Google search interfaces and avoid relying on unreliable public APIs as permanent infrastructure.
- Preserve search quality under the ₹0 budget. Keep search failures isolated from playback, downloads, and authentication.


- Owner correction (2026-12-16): public video metadata discovery must not require a manual publisher approval or a positive safety certificate. Keep explicit blocks, withdrawals, opt-outs, real video evidence, legal/access rules and privacy. Unknown is not certified safe. No new product restrictions without owner direction. Owner clarification: Mobster is a universal video search engine, not a category-curated video platform. Topic, genre, publisher niche and the presence of video podcasts are not standalone release failures. Focus on verified video evidence, relevance, broad coverage, and existing explicit legal/access/safety obligations; do not add arbitrary topic filters or confuse media-type validation with editorial curation. Verify independently where possible; request Termux only for genuine inaccessible-runtime/device blockers.

- Owner correction (2026-12-17), updated 2026-12-28. Eligible submissions trigger discovery, publisher validation, durable index growth and progressive ranked results regardless of cache depth. Publisher and topic diversity must grow autonomously. Keep automatic indexing and avoid operator-selected publishers. Background open-web discovery complements demand discovery. Use the existing Google adapter only when authorized and free. Respect publisher controls. Measure real submissions separately on empty and populated indexes. Report live misses and distinguish them from fixture tests. Public metadata grants neither reuse rights nor a general-audience certification.

- Owner clarification (2026-12-17): no static provider list may define search coverage. Independent public URL discovery and crawl-link expansion must be query-addressable through the existing durable frontier, with publisher/topic breadth growing autonomously. External indices are optional inputs, never the serving authority. No additional manual indexing or provider-only milestones.

- Owner clarification (2026-12-16): do not equate a fixed list of generic queries with real-world search quality. Evaluate natural, long-tail, ambiguous, multilingual, misspelled and unexpected queries, including independently supplied workloads. Keep exact-title smoke controls separate from intent coverage and judged relevance. Never use evaluation queries as hardcoded results or discovery seeds to inflate benchmarks.

## Playback and platform

- Keep one authoritative playback/session ownership layer, while respecting separate interaction surfaces for video/Shorts and music. All in-app playback uses the three Mobster native experiences only; no provider-specific embedded player or browser-rendered media fallback. Provider pages without authorized native streams must report unavailable, not start another player. See [the source-grounded persistent playback roadmap](docs/MOBSTER_PERSISTENT_PLAYBACK.md) for the three logical sessions, ownership, lifecycle and verification contract.
- Owner revision (2026-12-26): all previous video/Shorts navigation, mini-player interaction and gesture decisions are superseded. Use the researched official YouTube Android interaction baseline recorded in [the current player contract](docs/MOBSTER_PLAYER_MOTION.md). Preserve Mobster's brand and authorized access; never copy proprietary assets or infer that a source denial can be bypassed. Music behavior, full player, queue and navigation are independent; restore only the earlier compact music mini-player visual controls.
- Preserve working playback and downloads. Integrate UDM capabilities into Mobster while keeping a single ecosystem and avoiding duplicate user accounts.
