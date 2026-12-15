# Mobster algorithm guide implementation

Owner references (15 December 2026):
- Endless Feed Architecture in Meta & YouTube and Implementation Blueprint for Mobster, pp. 1–5.
- Zero-History Music Recommendation & Search Ranking, pp. 1–5.

These are architecture guides, not evidence of Mobster's performance or access to commercial platforms' proprietary models. The current owner-approved mixed Home/Discover navigation supersedes the separate feeds and visible shelves suggested in the guides. No new required onboarding, precise location collection, provider account access, paid GPU or infrastructure.

## Existing source audit (targeted, not full runtime verification)

- Existing feed repository: signed session/account/surface/query-bound cursors, bounded ranked windows, pending IDs and served ledger.
- Existing Android feed: virtualized lists/pagers, lookahead, cache and media lifecycle policies. Measure latency, dedup and memory; do not claim 60 FPS or instantaneous transitions without device evidence.
- Existing recommendation engine: explicit identity-scoped follows/subscriptions, temporal interests, session sequence, multi-objective retention/satisfaction, contextual exploration, diversity policy, optional hybrid recall and deterministic hashed title vectors. Retain these authorities; do not add a parallel recommender.
- Existing Mobster video search: strict video eligibility, query relevance tiers, optional vector/semantic retrieval, account-opt-in re-ranking within tiers and signed cursors. Do not alter external provider query/ranking contracts.
- Native music search gap: title/creator query admission previously fed into the discovery ranker without a hard query-intent ordering. This slice expands prefix/topic retrieval and makes exact normalized title/artist and phrase matches lead within a ranked window. It reuses the recommendation order for a bounded behavioral signal and the existing hashed lexical encoder for metadata similarity. Eligibility, cursor scope and pending ledger remain unchanged.

## Algorithm and scope

Guide's illustrative search weights: lexical 0.45, semantic 0.25, regional completion-decay 0.20, session 0.10. This slice intentionally does not claim these are fully implemented: the 0.25 term is a lexical metadata cosine proxy, 0.10 is existing rank order (not a separately trained session vector), and verified regional completion aggregates are unavailable. Exact relevance tiers take precedence over those bounded tie-breakers. No external provider changes. Native music results remain chronological-window retrieval; exact results in older windows are not guaranteed first globally.

## Remaining work in order

1. Verify current migrations, Python tests, Android compilation, runtime and native search query plans; audit the entire dependency chain before extending.
2. Improve existing search retrieval to query-relevance keyset/continuation across the entire eligible catalogue, add bounded typo recovery, and reuse available verified semantic index rather than a second vector store. Keep exact/numbered intent and eligibility protected.
3. Validate existing cold-start language/context, exploration and session adaptation on Home, Discover and Music, including guests. Context should be optional, coarse and privacy-preserving; no hardcoded mood guesses or required setup. Use internal retrieval lanes, not visible shelves.
4. Evaluate decay-weighted completion, artist diversity, actual watch-time accuracy, interaction calibration, and session feedback. Do not fabricate audio features, regional statistics, or proprietary embeddings.
5. Benchmark cursor/lookahead, cache-first viewport stability, adjacent clip decoder pooling, artwork budgets, next-track-only audio preload and one focused live player. Use existing delivery infrastructure; new paid services are out of scope.
6. Continue external publication detection based on Mobster's own subscriptions and default-on meaningful notifications. External provider search operations remain unchanged.

Do not report completion or production readiness until measured. No APK or deployment in this slice.

## Relevance-keyset implementation checkpoint

Migration 089 adds native music SQL query tiers, including conservative whole-title/creator trigram typo recovery. Native search now selects the highest eligible relevance tiers across the catalogue before opening its bounded ranking window. Signed cursors carry the tier plus chronological tie-breakers and are versioned separately from old music-search cursors. Python uses the SQL tier as the authority and retains bounded behavioral/metadata ordering within a tier. No changes to external search. Mutable catalogue metadata can still move between keyset positions; this is not a frozen search snapshot. Full PostgreSQL rehearsal, extension availability, query plans at scale and latency tests are pending. The tier expression may scan a large eligible catalogue; optimize recall/indexes after measuring. Pretrained semantic retrieval and real regional completion aggregates remain pending.

## Cold-start and session evidence checkpoint

The existing ranker already has language-fit, temporal interests, sequence modeling and contextual exploration. Do not build another recommender. Supply coarse OS base language hints to the existing feature on Android and optional Accept-Language on native discovery GET requests; keep region, IP and precise location out. Preserve available language metadata through mixed-page re-ranking. Native search and external provider operations are unchanged. Language is a weak ranking signal, not an eligibility filter or inferred taste. Remove duplicate raw creator/topic affinity accumulation from Android event-derived profiles; keep one qualified watched-title entry per media identity for existing candidate recall. The shared collapsed feedback model remains authoritative for interactions. Temporal interest uses a minimum five-second threshold for proportional progress, and a post-watch swipe no longer adds negative skip evidence to temporal interest. Source parity maintained. No forced onboarding, time-of-day mood assumptions, or fabricated regional completion counts. Tests authored; full checkout, Android compilation, latency and runtime checks pending. Remaining: verify signal collection, tune cold-start exploration from observed outcomes, evaluate metadata/semantic retrieval and next-page responsiveness.

## Multi-interest similarity recall checkpoint

Audited existing Android sparse curated-concept vectors, native catalogue lexical ANN, and optional pretrained E5 video-search retrieval. Reused native catalogue ANN schema and hybrid recall: up to three separate recent interest directions, bounded candidate lanes, current account eligibility before LIMIT, negative-evidence preservation, and topic fallback when ANN fails. The existing cursor ledger and serving eligibility remain authoritative. No external provider search changes, new vector database, model download, flags enabled or schema applied. This is improved hashed-lexical recall, not new pretrained semantic retrieval. Device and database benchmarks remain pending.

## Consumption evidence checkpoint

Video and Shorts previously used playhead position as watch duration; seek/resume could falsely inflate retention and reaching the end falsely emitted completion. Both now reuse one conservative interval meter: actual advancing playback time only, explicit discontinuity resets, bounded unique media coverage (80% provisional completion threshold), account/media identity guards. Resume checkpoints remain separate. Home taps are no longer watch starts and Shorts READY is no longer consumption. Current implementation is screen-scoped; continuity across surface recreation, audio/external playback paths, historic position-derived signals, and full Media3 lifecycle behavior still require audit. Existing multi-objective scoring now applies a 30-day decay to timestamped objective evidence, with impressions not refreshing old completion evidence. Existing Android/backend Python modules remain identical. No additional database, external-provider ranking or UI controls. Thresholds require outcome calibration. Unit coverage authored; Android and production verification pending.

## Cross-format feedback checkpoint

Home's existing static-impression collector now measures bounded, stationary viewport exposure for the most visible eligible image/text post (5/10/20 seconds, not reading proof). Discover measures only its settled image page. Android preserves media type and static duration in the existing local feedback store and the local collapsed ranker uses the same image/text evidence rules as the server. Reactions on immersive images are scoped to Discover. Native Music service reuses WatchEvidenceMeter rather than its prior elapsed-tick accumulator; an end-of-track event only earns completion with at least 80% unique coverage, and seeking resets sampling. No Pulse expressions or live dwell are used as ranking evidence. No additional backend or database; external provider search unchanged. Static evidence is local personalization only in this slice: server feed exposure/session event routing and external music/live consumption still need verification and integration. Full Android compilation and end-to-end tests remain required.

## Engagement synchronization checkpoint

The previous static event fields were accepted locally but rejected by the optional cloud snapshot validator. Native image/text dwell now travels through the original feed exposure session to the existing /feed/events endpoint (server catalogue hydration and exposure checks remain authoritative). No provider events, Pulse expressions or unrelated profile views are forwarded. Failed telemetry is best-effort; the local signal survives, and it is never retried with a different account or token. Native Music retains the existing event endpoint. Explicit opt-in snapshot transfer remains manual, revision guarded and separate from normal feed telemetry; the validator and client now support bounded static evidence and exact native audio UUID references, and snapshots exclude server-derived account/library signals. No new schema, backend, or automatic personal-history upload. Full device/network verification and external Music/Live evidence remain pending.

## Adaptive feed ordering checkpoint

Existing accepted engagement writes emit a coalesced local invalidation for meaningful watch, static dwell and deliberate interaction evidence; no extra event log, network poll or model. Home and the main Discover pager reuse rankMixedPage for the next bounded 120-item window, retaining the farther tail in its existing order after applying explicit exclusions across all unseen candidates. Preserve the high-water exposed prefix and Discover's prepared-neighbour window; recheck the visible frontier after asynchronous ranking before committing. Scoped search Shorts do not adapt this way. No forced refresh, playback restart or cursor reset. Device frame pacing, actual recommendation improvement and full Android regression checks remain pending. Music queue remains stable rather than silently reordering chosen tracks; subsequent retrieval uses existing ranking. External-provider search unchanged.
