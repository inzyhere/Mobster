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

## Feed performance checkpoint

Audited existing lookahead, checkpoint stores, Coil artwork cache, shared Home preloads and Discover decoder pool. Removed the separate Home periodic staging request and new-content banner: automatic cursor lookahead remains the replenishment authority. Home checkpoints now follow displayed ranked order, preserve the nearest restorable public non-live video anchor, and materialize at most 64 disk or 200 memory entries; Discover similarly skips transient mixed entries. Artwork lookahead resolves actual visible row keys rather than offsets into mixed lists. Home discards stale speculative successors after reranking without releasing the attached player or affecting music. The second Discover decoder/preload tier now requires validated fast unmetered connectivity and non-low-RAM device in addition to memory headroom. Existing cache and decoder infrastructure reused; no claim of measured FPS, memory use or startup latency. Full build and device benchmarks required. Long-session in-memory feed metadata remains unbounded and needs a separate identity/cursor retention design; do not trim exposed rows blindly.

## Long-session retention checkpoint

Home now retires metadata only when the settled generic feed has over 512 displayed rows and the viewport is more than 128 rows into the feed; retain 128 rows behind the viewport, all visible and unseen rows, and existing cursor state. Compaction is disabled during active playback, scrolling and covered surfaces. An exact, bounded 4096-identity session ledger prevents immediate rediscovery of retired provider and native items; very old identities can recur when evicted, and full historical back-scroll is intentionally not retained. Discover still retains in-memory page metadata because index-based decoder registration needs an atomic rebase design. Home and Discover reuse existing account preference stores with at most eight page entries (15-minute TTL), bounded allowlisted non-live public metadata rather than raw discovery responses, and sanitized legacy fallback snapshots. Actual heap, scroll-anchor and decoder continuity require device testing. No changes to backend cursor protocol or external search. No APK or deployment.

## Discover long-session retention checkpoint

The main Discover mixed-media pager now reuses the bounded exact retired-identity ledger. Normal compaction starts above 512 retained rows and preserves 128 consumed rows behind the settled anchor; Android memory-pressure callbacks may trigger compaction above 128 rows with 32 retained behind. Never remove the current page or unseen tail. Wait for current, settled and target page agreement and no in-flight scroll or load; keep the keyed item and offset on remeasure. A generation-relative absolute base index is passed to existing decoder registration and engagement positions, so prefix retirement does not change the active decoder rank. Preserve provider/native cursors and ranking authority; remove retired exposed keys and reject retired identities from appended results. Explicit search queues are not compacted.

On delivered Android trim/low-memory callbacks, discard only inactive registered sources and an unpromoted standby; keep the active source, including a promoted standby, and inhibit new standby allocation for 30 seconds. Re-resolve an evicted source when its page needs preparation again. Actual callback delivery depends on Android version; this is not a hard heap limit. Old dedup identities may recur after ledger eviction. No backend, external search, navigation or paid infrastructure changes.

Verification: Git blob 58afaf6a9c70f735b5298ad6f850e85665fbb6e3 matched the locally compiled pure Kotlin retention helper. Four isolated scenarios passed (anchor/unseen tail, settle/boundary checks, pressure thresholds, repeated compaction with 99,952 retired identities and 4,096 retained). JUnit cases added. Android compilation, Compose viewport continuity, Media3 active/standby eviction, and measured heap/performance remain unverified; no APK or production deployment.

## Shared resource lifecycle checkpoint

The existing process-wide playback engine now owns a single monotonic 30-second speculative-work cooldown on delivered memory-pressure callbacks. Independent registration state prevents duplicate successful network, receiver and component callback registrations if another registration fails. Home successor resolution, Discover inactive sources and standby allocation, Music speculative warmup, and artwork prefetch observe this shared deadline; active playback and committed handoffs are not intentionally evicted. The playback service cancels pending handler callbacks during destruction and releases stale speculative audio work even when the queue has no eligible successor. No new cache, player, background poller, or socket manager.

The existing account-scoped realtime connection now closes its bounded eight-entry mailbox on overflow, cancels queued signals in cleanup, and applies a single 25-second opening/initial-frame deadline where reset or initial scope data is required. The current gateway authenticates before acceptance and may send no initial event for a valid cursor-only idle resume, so that case remains online without a spurious timeout. Gateway wire protocol and backend are unchanged. Five isolated Kotlin mailbox/deadline scenarios and 10,000 repeated overflow cycles passed against source matching Git blob 5bd7187435017c824b1dacaf35343bd900e6968d; five JUnit tests authored. Android integration, actual memory callback delivery, heap profiling, playback continuity, and live socket behavior still require device or deployment verification. Targeted audit only; complete app-wide lifecycle and provider-specific checks remain pending. No APK, production deployment, or paid service changes.

## Account HTTP transport efficiency checkpoint

The existing MobsterSession account API transport now uses the app's existing OkHttp dependency instead of constructing HttpsURLConnection requests. Standard, storage and upload timeout variants share one connection pool and dispatcher (32 global asynchronous requests, 8 per host). Existing 15-second connection and 20/60/180-second read budgets remain; corresponding write budgets are explicit. Coroutine cancellation cancels the underlying HTTP call, and response bodies close on success or failure. Redirects, disk HTTP caching and automatic connection-failure retries remain disabled; one-shot mutation bodies prevent protocol-level follow-up replays. This is client cancellation, not a guarantee that an already accepted server mutation is rolled back.

Decoded response budgets: existing 2 MiB search limit, new 8 MiB general JSON limit, and 64 KiB error-body limit. Error status survives an unreadable/oversize error body. Existing endpoint contract, JSON and upload payload handling, authentication, token rotation and write ordering are preserved. The authentication mutex still serializes ordinary account operations across network waits; changing that safely requires auditing backend token invalidation and mutation ordering. No changes to provider ranking, playback transport, WebSocket, or backend routes; no new dependency or cache.

Seven isolated Kotlin response-limit scenarios passed against source matching Git blob b4d6883d7f8a9175a186c175f8e8c63df9ebbd17 (UTF-8, boundary, declared and streaming overflow, understated length, empty body, endpoint budgets); corresponding JUnit cases added. Android compilation, actual connection reuse, cancellation and mutation behavior, upload compatibility and backend latency remain unverified. No APK, CI dispatch, or deployment.

## Authenticated metadata concurrency checkpoint

Backend auth_service.py replaces the access-token digest on rotation and detects refresh-token replay. Existing durable single-use refresh rotation and serialized ordinary writes remain authoritative. The Android account session now allows only three audited GET metadata routes (profile, unread notification summary, hidden creators) to perform network I/O outside the credential mutex, with no changes to backend routes or auth semantics. Their token acquisition and response validation still use the session mutex. No parallelization of feed/session-bearing reads, grants, security operations, or ordinary mutations.

Identical concurrent metadata requests share immutable JSON text only while a flight is active, keyed by session, local mutation and credential generation plus exact path. Each caller receives its own parsed JSON. The flight registry is bounded at 32 entries; overflow uses the existing bounded HTTP dispatcher independently. A cancelled follower does not cancel its leader; a cancelled leader releases followers for replacement. There is no completed-response cache or new background worker. Session replacement (including signing in again to the same account) invalidates old results; credential rotation changes the flight key. An overlapping local mutation invalidates read snapshots, and an unauthorized response using a superseded token may retry with the new token. At most one replacement attempt for either condition; no automatic retry of mutations, rate limits or generic failures. A currently invalid credential retains the existing invalidation behavior. Existing out-of-lock cloud transfers are fenced against session replacement and invalidate overlapping read snapshots without blocking cancellation on another network-held mutex.

Verified nine standalone Kotlin scenarios against source matching Git blob 5222dd283a5fe5b5aa2920282aa6f4949d12a476: route allowlist, session/mutation/credential fences, 101 concurrent identical callers sharing one fetch, no completed cache, independent follower cancellation, cancelled-leader replacement, shared failure recovery, generation isolation and capacity fallback. Eight JUnit cases added (two standalone scenarios combined in one test). Full Android compilation, live token-rotation races, server-side latency, transport cancellation and UI freshness still require integration testing. External server mutations are not fenced by the local mutation counter; existing realtime invalidation remains responsible for them. Other authenticated routes retain their existing ordering. No backend deployment, APK build, or CI dispatch.

## Backend media-delivery efficiency checkpoint

The existing ranked-feed HTTP route now asks the Neon media delivery adapter for an item's inline media and poster together. One source authorization query and one original-object version inspection are shared within that item only; the derivative still requires its own poster lookup and object-version verification. The authorization SQL and its parameter bindings are unchanged, including exact post attachment, follow/block, owner activity, publication, moderation, rights and safety gates. No cached authorization or signed URLs across requests, items or viewers. Non-video thumbnail-only requests, and invalid or anonymous video-only grants, now return before unnecessary source I/O. The single-purpose playback, rendition, HLS and download paths still use the same verifier with their existing distinct permissions. Adapters that only support individual grants retain the prior HTTP path; a failed shared call is not silently retried.

For an eligible video with a poster, source authorization and original-object inspection counts fall from two each to one each per ranked-feed item. This is an operation-count reduction, not a measured end-to-end latency improvement or elimination of all per-item database calls. Existing poster verification and URL validation remain.

Verification: 16 adapter unit tests executed successfully using local copies whose Git blob hashes match media_delivery.py (bd67409afa8c3d4a5d09fe6265ff675b54b5dec7) and test_media_delivery.py (c0566ef560ac08d99e2398743e7fa1c01dd190ea). Database, storage and poster resolution were mocked; unrelated offline policy and poster imports were stubbed for the isolated suite. Seven new adapter cases and two HTTP integration regression cases authored; the latter were not executed. Full repository checkout was unavailable from the isolated runtime; no PostgreSQL server/driver or live query plans were available. WSGI currently opens fresh connections for bearer checks, rate limiting and route handling; bounded pooling, actual indexes/EXPLAIN analysis, remaining per-row queries and integration load tests are pending. No migration, new dependency, APK, manual CI dispatch or production deployment.

## PostgreSQL connection lifecycle checkpoint

The existing WSGI synchronous connection factory now supports a single lazy, process-local official psycopg pool (psycopg_pool 3.2.8) shared by bearer authentication, rate limiting, HTTP routes, search, discovery and synchronous realtime database jobs. Migrations and the asynchronous LISTEN connection retain their separate direct connections. Pooling is deliberately opt-in via MOBSTER_DB_POOL_ENABLED=true; the default retains direct connections until a disposable PostgreSQL rehearsal and actual Neon DSN compatibility test pass. MOBSTER_DB_POOL_MAX_SIZE defaults to six, accepts 2–16, and applies per worker process, not per deployment. Zero minimum, 16 queued acquisitions, 12-second acquisition timeout, 60-second idle shrink interval, 600-second connection lifetime, two pool maintenance workers. Account for all processes and the separate listener when setting the database connection budget.

ConnectionLease preserves existing explicit-close and successful/failed context-manager transaction semantics. A returned lease cannot be used again. The official pool rolls back outstanding transactions and validates connections; the reset callback executes DISCARD ALL in autocommit before reuse and prepared statement caching is disabled. Verify session reset and PgBouncer/Neon compatibility against the actual DSN before enabling; do not assume session-level settings survive transaction pooling. A checkout failure never opens an unbounded direct fallback connection. Pool acquisition failures in rate limiting return 503 and Retry-After instead of bypassing quotas. The previously existing direct-connection failure policy is unchanged. No schema, auth token, ranking or storage changes.

Verification: 11 isolated Python tests passed against exact committed pool and test source blobs (13bbbbf125445edf396b3b699df2fff67f3bc738 and fa7904d7247c956175bcd3d25a2ed6410dc534b5); the live PostgreSQL test was skipped and the HTTP middleware integration case was not run in the isolated checkout. The mock suite tests factory initialization under 32 concurrent calls, lease lifecycle, reset invocation, checkout failure and fork protection; it does not prove real connection reuse or server-side reset. psycopg/psycopg_pool could not be installed in this environment. Full integration tests, actual connection/transaction metrics, index/EXPLAIN analysis and remaining N+1 queries are pending. No production environment flags changed, no deployment, migrations, APK build or CI dispatch.

## Index-aligned ranking history checkpoint

Read-only inspection of the FluxHub Neon production schema confirmed existing ordered indexes feed_event_account_recent_idx, feed_event_session_recent_idx, feed_event_music_account_idx and feed_event_music_session_idx. The existing content, feedback, following and session indexes were also inspected. No duplicate indexes or migration were introduced.

The existing ranking-profile retrieval now uses explicit account and anonymous-session query lanes. Each eligible lane reads at most 500 recent matching events, then a disjoint UNION ALL retains the global latest 500, returned chronologically using the unchanged event-row tie-break. Music uses a literal surface predicate to align with its partial indexes; other surfaces retain the previous all-surface history policy. No-identity requests skip the history query. Candidate hydration, following signals, ranking weights, exposure and cursor contracts are unchanged.

Read-only PostgreSQL equivalence verification: a synthetic 3,000-event CTE (multiple owners, sessions, tied timestamps and mixed surfaces) returned identical ordered event IDs in all five old/new comparisons: account+session Home (500), account+session Music (500), account-only Home (500), guest Music (400), guest Shorts (500). Production EXPLAIN without ANALYZE, using synthetic UUID literals, showed the original combined Music predicate using a bitmap scan and sort, while the new query uses ordered scans of both existing Music indexes with Merge Append and LIMIT. The production event table has an estimated zero live rows; planner total cost for that particular empty-table comparison was 9.51 old vs 16.33 new, so no measured latency or cost improvement is claimed. Five Python regression cases authored but not executed in the isolated environment (no full repository checkout). Actual populated-table EXPLAIN ANALYZE, remaining per-item queries, feed candidate topic aggregation, auth write frequency and pooling integration remain pending. No production data or schema mutations, deployment, APK or CI dispatch.

## Bounded feed candidate topic hydration checkpoint

The existing ranked-feed candidate query now selects its bounded window in a MATERIALIZED CTE before aggregating topic names and IDs for those selected rows. The primary-key uniqueness of content, creator and social-post joins allows removal of the old topic fan-out and pre-limit GROUP BY. Topic admission, native catalogue rules, block/follow/visibility/moderation predicates, recommendation suppression, hybrid strict eligibility, keyset ordering, music relevance tier, cursor parameters and ranking weights are unchanged. Both ordinary and hybrid recall paths use the same query transformation. No new indexes, cache, migration or dependencies.

Verification: read-only Neon SQL comparisons of the original and transformed base queries returned identical ordered row values in 7 scenarios (Home, Shorts, Music, signed Home, topic, creator, pending). Another 7 comparisons with native catalogue, suppression, actual selected pending/creator IDs and hybrid strict predicates were identical; several cases had no matching rows. A synthetic PostgreSQL CTE with 1,000 candidates and 4,002 topic associations returned identical ordered results for the bounded 81 candidates, including 27 untagged candidates. This is structural/equivalence validation, not a latency benchmark. Two Python regression cases authored, not executed. Full repository/runtime tests remain pending.

Release blocker discovered: production's highest recorded migration is 060, and the native Music relevance function mobster_music_search_tier(text,text,text,boolean) from migration 089 is absent in both production and the existing native migration rehearsal branch. The attempted live Music relevance SQL comparison failed for that reason. Rehearse and reconcile pending migrations before deploying current source; do not apply production DDL as part of this optimization. Redundant auth writes, remaining transaction and N+1 audits, and populated-table benchmarks remain pending. No database mutations, production deployment, APK or manual CI dispatch.

## Authentication activity-write checkpoint

Every bearer validation still checks its exact digest, revocation, access expiry
and active account in PostgreSQL. Session activity metadata (not passkey usage)
is now touched at most once per 60 seconds per session through ordinary bearer
checks; token rotation retains its existing timestamp update. A recent session
uses one read and no update. Null/old timestamps use a conditional UPDATE with
the same credential gates and a RETURNING owner. A lost update race revalidates
the current credential before returning; no authentication cache, token
lifetime change or new dependency. The 60-second granularity is an intentional
activity telemetry tradeoff; no session expiration or revocation uses this
timestamp in the inspected authentication paths. Rehearsal catalog inspection
found no function, view, index or constraint depending on it; the session
revocation trigger is unchanged.

Real PostgreSQL probes on the migrated rehearsal branch used the exact new
lookup and touch SQL with synthetic rolled-back fixtures: first touch, 100
recent reads, redundant touch rejection, exact 60-second boundary, old digest
rejection after rotation, revoked, expired and suspended-owner rejection.
Zero probe accounts remained. The inactive-account fixture initially used an
invalid enum value; the corrected suspended-account probe passed. Six Python
mock regression cases added but not executed here. No true concurrent
multi-connection load test or measured latency/WAL improvement yet. No
production database writes, deployment, APK or CI dispatch. Connection pool
runtime validation remains pending.

## Rate-limit transaction checkpoint

The existing database-backed limiter reserves ordered per-client/global
minute/global day buckets using one connection and transaction instead of a
separate connection and commit per bucket. Both individual and batch provider
routes share the same quota definition; limits, HMAC identities, route
protection policies and per-lane charging remain unchanged. All buckets use
one request-time snapshot. Denial commits the charged prefix (including the
denied bucket) and skips later buckets; database errors roll back all charges
in the reservation. Existing protected-route 503 and pool-exhaustion behavior
are retained; existing fail-open routes were not expanded. No network request
is performed while a quota reservation holds its connection.

Opportunistic stale-bucket cleanup now runs at most once per reservation,
limits each delete batch to 256 rows, and uses SKIP LOCKED rather than waiting
for other requests' rows. No new schema, indexes, cache or dependency.
For an admitted three-bucket request the connection and commit counts change
from three to one, not the three authoritative bucket UPSERTs.

The exact UPSERT SQL from blob `f7a82e8f66252cfbdf338374633c6d120541c55d`
passed a real PostgreSQL rehearsal probe: seven attempted reservations with
limits 6/3/60 yielded three admissions, four denials, bucket counts 7/6/3
and correct rollback after a simulated failure. Synthetic changes rolled
back. Five new Python regression tests and existing route contract test
updates were authored but not executed. The cleanup SQL itself, full WSGI
integration, multi-connection contention and latency/load benchmarks remain
unverified. No production mutation, deployment, APK or CI dispatch.

## Comment metadata and notification write checkpoint

Comment page attachment hydration now uses one UNION ALL query for verified
catalogue images and verified comment-gallery media, instead of two separate
queries. The schema's mutually exclusive attachment constraint, existing
asset/origin eligibility, owner/post matching, object-version requirement,
response shape and empty-page fast path are preserved. Both types are read
within one statement snapshot. Comment likes and replies were already
batched; no parallel metadata service was added.

Notification read/unread mutations now restrict updates to actual state
transitions, preserving recipient scope, dismissal semantics and identical
accepted responses for absent or inaccessible IDs. Existing read timestamps
are preserved; retries do not create redundant row versions. No notification
visibility policy, index, migration or dependency changed.

Actual PostgreSQL rehearsal probes passed: five synthetic comments with
verified catalogue, verified gallery, unverified gallery, unverified
catalogue and text-only cases returned exactly the two eligible attachment
rows using the new SQL. Notification state tests verified actual row counts
for read, duplicate read, foreign owner, unread, duplicate unread, dismiss
and post-dismiss read. All synthetic fixtures rolled back; zero probe accounts
remained. Three Python regression cases authored but not executed. No
production mutation, deployment, APK or CI dispatch. Cross-item media
authorization batching, full backend/device tests and load measurements
remain pending.

## Feed page media authorization checkpoint

The native feed adapter now groups inline media authorization into at most
eight occurrences per SQL statement, with a maximum of 50 page positions.
The original 13-parameter asset authorization predicate was extracted
byte-for-byte and is shared with the existing single-grant path; the batch
binds that predicate to each typed request row and its viewer. Results are
keyed by the original page position, never by asset ID alone. Duplicate or
invalid positions are rejected before signing. Public, followers-only and
blocked-account rules remain unchanged. No permission result or grant is
cached across pages, viewers or requests.

Each authorized occurrence still independently validates the immutable object
key, stored version, media type, MIME and current storage fingerprint before
signing. Poster authorization/version checks, download, HLS and rendition
paths remain independent. The HTTP feed prefers the page adapter when present
and retains compatibility with older adapters; failure of the page adapter
never causes fallback authorization retries. HTTPS URL validation remains in
place. A group is authorized before its individual storage checks, so actual
authorization-to-signing delay depends on storage latency; measure this before
expanding the group size.

Real PostgreSQL rehearsal rollback probe with eight request contexts passed
for a follower (positions 0,2,4), non-follower (0,4), anonymous viewer (0,4)
and blocked follower (none). Fixtures covered public and private assets,
public and followers-only posts, wrong attachment, unverified upload,
withdrawn asset and missing post. Zero synthetic accounts/content remained.
Original SQL text and all 13 placeholder bindings checked. For 50 eligible
occurrences, original-source authorization statements fall structurally from
50 to at most 7; this excludes independent poster queries and storage checks
and is not a measured latency reduction. Three adapter and two HTTP Python
regression tests authored but not executed. Storage integration, populated
feed latency, concurrent revocation behavior and full backend/device tests
remain pending. No new schema, dependencies, production mutation, deployment,
APK or CI dispatch.

## Feed poster metadata batching checkpoint

The bounded feed-page authorization query now joins ready poster metadata
only for requested video thumbnail positions. The existing poster readiness
predicate is shared verbatim with standalone poster grants; the join is
bound to the exact authorized source digest. A missing derivative retains
the original authorized row. The original and poster object-version checks
remain independent, and both delivery paths reuse the same poster signing
helper. No persistent authorization or storage fingerprint cache was added.

For a page containing 50 eligible videos with poster requests, original
authorization and poster metadata reads structurally decrease from at most
57 statements (7 authorization groups plus 50 poster reads) to 7 group
statements. This does not reduce the required original/poster storage
version checks and is not a latency benchmark. Metadata for a group is
read before individual storage checks; concurrent revocation and timing
remain runtime validation requirements.

Real PostgreSQL rehearsal rollback probe passed seven request positions
covering ready, stale, pending, wrong-source-digest, missing, unauthorized,
and media-only poster cases. Six original-source rows remained authorized,
and only the requested ready poster joined. Existing poster predicate
verified unchanged; zero synthetic accounts/content remained. Three new
Python regression tests authored but not executed. No migration, production
mutation, deployment, new dependency, APK or CI dispatch. Full storage
integration and playback startup benchmarks remain pending.

## On-demand playback source verification checkpoint

Catalogue and public-post video playback grants now bind the existing Neon
delivery adapter to one response, one connection, one viewer and one
asset/post/media context. Original media must be authorized, its immutable
object inspected and its URL successfully issued before optional thumbnail,
rendition or HLS grants can reuse that verification. No downloads, guest
grants, other adapters or other media types use the scope. Existing optional
derivative helpers and savepoints are retained.

Reuse is checked against a two-second monotonic window measured from the
start of the latest source verification. Later optional calls rerun all
source gates and the storage fingerprint check; a changed or denied source
disables further optional grants in the scope. No persistent cache, cross-
request grant reuse, new storage service or new permission predicate. Each
derivative retains its own checks. This is a bounded reuse policy, not
instantaneous revocation of issued URLs or a hard network timeout.

When original, thumbnail, renditions and HLS grants all begin within that
window, source verification calls structurally decrease from four to one
(three fewer source SQL reads and storage HEAD requests). Derivative queries,
HEAD requests and signing are not included; actual latency is unmeasured.

The exact new scope source excerpt (SHA-256
04877bb6f7efd70eb7adb38cfaf9877710c17d3aabac88f75e5cdcb3654cf7cd)
passed eight isolated mocked-adapter scenarios: four-grant reuse, context
and purpose rejection, boundary refresh, changed-source denial, denied
primary, failed primary signing, separate response isolation and other-
adapter compatibility. Three repository regression tests added but not
executed as part of the full backend suite. No live storage, concurrent
revocation or playback startup benchmark performed. No schema change,
production mutation, deployment, APK or CI dispatch.

## HLS package inventory and segment expiry checkpoint

Package eligibility and complete verified object-ledger retrieval now use a
single PostgreSQL statement snapshot. The existing source/version, viewer,
block, readiness, reservation, object-version and deletion predicates remain.
The bounded 200-row inventory is still compared exactly (paths, sizes, hashes)
against the validated package manifest, rather than accepting counts alone.
Package validation statements change from two to one. Original-media
authorization, the segment-specific current ledger lookup and both source and
segment storage fingerprint checks remain independent.

Segment requests with less than 60 seconds of parent capability lifetime
remaining are rejected before HLS authorization opens its database connection
(the outer API rate limiter still applies). The direct segment helper checks
expiry before its database read, after storage inspection and after signing.
No change to token format, TTL, manifest paths, rate limits or storage grants.

Real PostgreSQL rehearsal rollback probe passed six cases: complete ledger,
deleted object, missing object version, differing digest, stale package and
blocked viewer. Thirteen isolated Python tests passed on exact SHA-256-verified
source excerpts of ready_package and segment_url/serve, using mocked DB,
storage, token reader and inventory validation dependencies. Four repository
regression tests added; full backend suite unavailable. No real HLS storage
redirect, client renewal or streaming latency benchmark performed. No
production mutation, migration, dependency, deployment, APK or CI dispatch.

## Android adaptive buffer ownership checkpoint

Home and Shorts previously allowed the device/network tuning observer and
active adaptive controller to overwrite the same mutable load-control policy.
A tuning update could temporarily replace low-memory or delivery-recovery
thresholds with generic preload defaults. The observers now update preload
depth/window as before, but request a fresh decision from the existing
adaptive controller rather than writing active buffer thresholds directly.
The active controller is authoritative after initialization. Equal normalized
load-control policy updates no longer republish the policy.

Existing Live/VOD thresholds and delivery, memory, startup and recovery
priority order were extracted into a pure Kotlin decision helper. No
threshold retuning, new player, source replacement, network request or
additional adaptive algorithm was introduced.

The exact helper Git blob 806e2bc77a3b2cfc4b344acff6b81e0775a7f7b9 was
compiled locally with kotlinc and passed all 32 Boolean signal combinations
against the existing threshold values and bounds. Four repository JUnit
tests were added but the full Android build and JUnit execution were not
performed. Static source audit confirmed that the two tuning observers no
longer directly update the shared load control. Device measurements, actual
buffering behavior, promoted Shorts standby adaptive ownership and native
grant renewal remain pending. No production mutation, schema change,
deployment, APK build or CI dispatch.

## Shorts adaptive controller ownership checkpoint

A promoted standby previously kept its warm-up-only load control and
854-pixel/1.5 Mbps track envelope while the primary player retained the
adaptive controller. The existing Shorts coordinator now retains the
standby's load control and transfers the existing adaptive controller
role to the active player on promotion or return to primary. The
previous listener/analytics controller is detached before a new one
attaches; a same-player bind retains the controller. Warm-up remains
conservative, and its failure listener ignores errors after promotion.
Reset, active source replacement, standby disposal and release use the
same ownership lifecycle. No additional player is constructed and no
active source is rebuilt merely to transfer adaptive ownership.

The exact pure Kotlin ownership helper (Git blob
cf5b3e25fa8986450ba7bf16feb7aad174a9155e) compiled and passed isolated
lifecycle checks for ordering, repeated binds, stale disposal, failed
attach, recovery and idempotent clear, plus 10,000 balanced simulated
handoffs. Three repository JUnit cases authored but not run. Static
inspection confirmed ownership transfer at promotion, primary return,
reset and release. Actual Media3 listener timing, promoted-device
buffering, combined allocator pressure and grant renewal still require
device verification. Existing standby/preload eligibility and player
count are unchanged. No production mutation, deployment, APK or CI.

## Native playback grant recovery episodes

Home/fullscreen native playback and Shorts now share a small, pure Kotlin
recovery budget. The existing on-error resolution and source replacement
paths remain authoritative; no parallel player or scheduled grant fetch was
introduced. Each consecutive failure episode allows at most two attempts,
first preserving the selected quality (except decoder failure in the watch
screen), then falling back to the original. Manual retry retains its reset
behavior. Fifteen seconds of observed forward playback with valid sample
intervals restores the budget, so a later grant expiry is not blocked by a
previous successfully recovered failure. Pauses, discontinuities, stalled
positions and missing samples cannot contribute to that interval. The
threshold is a recovery policy decision, not a measured startup target.

Shorts asynchronous recovery additionally checks the original player, media
item, error, manual retry generation, active page and account before applying
the refreshed transport. A late recovery must not replace a newer selection.
Existing position, playing/paused and volume preservation paths are retained.

The exact helper Git blob 11776f49dfd4dec475a7e97a2a09e5319b400c38
was compiled with local kotlinc and passed ten standalone scenarios, including
1,000 repeated bounded recovery episodes. Four repository JUnit tests were
added but not executed as JUnit. Full Android compilation, real grant expiry,
source-handoff timing, account transition and playback continuity are not yet
verified on a device. Recovery is reactive; no claim of seamless proactive
HLS renewal or uninterrupted transport is made. No production change,
migration, dependency, deployment, APK or CI dispatch.

## Native playback disk-cache isolation

Native community playback previously used the shared public disk-cache
factory in video submission, Home preload, Shorts preparation and quality
replacement. A signed transport URL is not an account-isolation boundary.
The existing playback cache now chooses a single uncached source factory
using the stable native community/music identity, not the CDN URL. Native
audio playback and warm-up reuse that factory rather than constructing
separate HTTP factories. The uncached path retains strict cross-protocol
redirect handling, bounded connection/read timeouts, and DefaultDataSource
support for inline captions. Public-media cache and external-provider
routing remain unchanged.

Native progressive Shorts no longer construct an independent speculative
standby source; they retain the existing primary preload manager. This is a
conservative choice to avoid duplicating short-lived account grants and
extra native transport requests. Existing live authorization transport,
explicit user-requested offline audio/downloads, and grant endpoints are
unchanged. Previously cached bytes are not retroactively erased by this
change; cache migration and account-transition playback ownership need
separate review. Proactive HLS renewal remains pending rather than forcing
a player restart on a timer.

Static review confirmed identity propagation through the five modified
playback source files, including both merged tracks, primary/preload,
Shorts quality/recovery, and native audio. Three Robolectric regression
cases added for native identity classification and inline-caption reading.
The Android SDK/Media3 runtime is unavailable in this execution environment;
no Android compilation, Robolectric execution, network capture, cache
filesystem verification, or device playback was performed. No new
dependencies, migration, production mutation, deployment, APK or CI.

## Native playback session ownership checkpoint

AccountReadFence exposes its existing session incarnation as an observable
generation, advanced by accept/forget but not ordinary token rotation or
metadata mutations. The community and native music playback resolvers stamp
local transport payloads with their issuing generation. Community grant
requests also guard session replacement at the account transport boundary.
Home/fullscreen submission, existing-source attachment, preload reuse,
Shorts registration/quality replacement, native audio queue handoff and
uncached native data sources check that generation. Uncached source reads
check before and after opening/reading; this is a client-side fence, not
revocation of a previously issued server URL.

The shared playback service observes session replacement, stops stale native
playback/queues and restricted foreground playback, and evicts old native
preloads while retaining unrelated active public playback. The Shorts
coordinator conservatively resets its existing source pool on session changes;
native resolution effects and recovery results are fenced accordingly.
No new identity system or player, and no grant persistence was added.
A previously resolved native watch view requires a fresh authorization on
retry after its session changes. Already-written disk-cache bytes are not
deleted by this checkpoint.

Exact AccountReadCoordinator.kt Git blob
5d47255fc532fa9a71ec4f5f2783e0321ae62c9d compiled locally with kotlinc and
passed six standalone checks: initial state, 100 credential rotations,
mutation/session distinction, cross-thread observation, repeated acceptance,
and 10,000 consecutive generation replacements. Two additional JUnit/
Robolectric regression cases authored but not run. Full Android compilation,
device-side session-transition timing, buffered-frame teardown, live grant
lease interaction, and previously cached bytes cleanup remain pending.
The new generation checks do not prove instantaneous network cancellation,
complete feed metadata isolation, or seamless proactive HLS renewal.
No production mutation, migration, deployment, APK build or CI dispatch.

## Legacy mixed playback cache retirement

The original mobster_media and mobster_audio streaming directories used
hashed keys without an auditable native/public distinction. Retire both
legacy caches instead of guessing which spans contained account media.
Application startup schedules the narrowly scoped cleanup off-main; the
shared source factory also initiates it if necessary. No legacy cache is
reopened. Use Media3 SimpleCache.delete with its database provider so
Media3 manages cache-index removal (rather than blindly deleting its files).
The replacement directories mobster_media_public_v2 and
mobster_audio_public_v2 keep the same 256 MiB / 128 MiB limits.
Explicit offline downloads, user media, preferences and history are outside
the two cleanup targets.

Until both old directories are absent, newly created public source factories
use the measured upstream without disk caching; a factory already created
in this mode is not reconstructed. Failed cleanup keeps that fallback for
the process and retries on the next process launch. No broad app-cache
deletion, repeated per-request deletion or persistent completion flag.
A one-time cold public cache after upgrade is intentional.

Exact LegacyPlaybackCacheCleanup.kt Git blob
b44567216c571efb6294e47706778fb55282105b compiled with local kotlinc and
passed eight standalone temporary-filesystem/concurrency scenarios,
including 1,000 concurrent start calls producing a single scheduled task,
partial and silent deletion failures, scheduler failure, clean install,
retry in a new instance, and preservation of unrelated files. The deletion
callback was a real temporary-directory delete, not Android SimpleCache.
Four repository JUnit tests authored but not run. Actual Android cache
database removal, upgrade behavior and player integration remain unverified;
this is not secure physical erasure of flash storage. No APK build,
production mutation, migration, new dependency, deployment or CI dispatch.
Proactive HLS renewal remains a separate task.

## Long-session playback source retention

Home direct video submissions previously added managed sources without
applying the same trimming path used by speculative registrations. Distance
alone also did not bound registries when multiple source identities shared
a rank, and Shorts had no count bound before the first visible rank was
established. Home and Shorts now share a pure retention decision: maximum
six registered entries per registry after trimming, with the attached source
protected even outside the current rank window. Existing distance limits
remain; nearer ranks win, with insertion order breaking ties in favor of
newer entries. Before an authoritative center exists, use count-only
retention rather than inventing a visible rank.

Home trims after attaching the new source, after speculative registration,
and after tuning changes. Shorts trims registration, rank transitions and
tuning changes; evicting an inactive standby also releases it through the
existing lifecycle. No extra player, preload manager or allocator added.
The six-entry bound is a conservative policy choice, not a measured
memory budget; separate audio warm-up and Shorts standby resources keep
their existing limits. This does not establish that native Media3 memory
or all decoder resources are bounded by six.

Exact PlaybackSourceRetention.kt Git blob
5bcf888ff86421d519b5196e282b513626828561 was reconstructed locally, hash
verified, compiled with kotlinc, and passed eight executable checks:
empty registry, unset center, active-source protection, colliding ranks,
nearest-rank priority, single-entry capacity, integer extremes, and 10,000
simulated handoffs. Five repository JUnit cases added, not executed as
JUnit. No Android compilation, heap/decoder profiling, or real Media3
handoff test. Proactive HLS renewal remains pending. No production mutation,
migration, new dependency, deployment, APK or CI dispatch.

## On-demand native HLS capability renewal

Native authenticated VOD capabilities last 300 seconds, with a minimum
60 seconds required for a new segment redirect. The existing native
uncached transport now carries a conservative elapsed-time deadline from
the initial grant request. A source-local renewal policy refreshes on
playlist/segment opens when no more than 90 seconds remain; no timer,
background polling or player reconstruction is introduced. Concurrent
opens share one synchronized renewal. The existing authenticated media
grant endpoint remains authoritative. Renewal requires the same API
origin, account session, viewer, content item, source type, asset and HLS
package; only the capability token in the requested relative path changes.
Decoded claims are used for client-side matching, not authorization;
signature verification and current permission/version checks stay server-side.
Public/external media, native direct-file transport and live grants are
unchanged.

The replacement deadline subtracts time spent acquiring the grant.
Failure backs off for five seconds while sufficient lifetime remains;
at 65 seconds or less the open fails into the existing recovery path.
Authentication is performed only on a loader thread, with a requested
12-second coroutine timeout (not a guaranteed hard network deadline).
Account generation checks still surround the transport open/read. Renewals
do not extend old signed URLs or relax server-side authorization. A new
package or unavailable HLS grant requires ordinary playback recovery.

The exact pure Kotlin helper (Git blob
ab7753ece5deb6a5310279e0fc9999c12abf443a) was hash-verified, compiled
locally and passed twelve executable scenarios, including 100 concurrent
opens sharing one refresh, monotonic-clock handling, pause/resume after
expiry, path preservation, foreign scope rejection, failure backoff,
same-second grants and renewal time deduction. Five repository JUnit cases
added but not executed as JUnit. Full Android compilation, actual Media3
loader cancellation/redirect behavior, real storage streaming and
long-session device playback remain unverified. No guarantee of gapless
renewal or measured latency improvement. No backend/schema change,
production mutation, deployment, dependency, APK or CI dispatch.

## Cross-surface playback identity checkpoint

Watch attachment and callback ownership now share a service-side predicate
matching the active playback key, attached MediaItem ID, validated catalogue
context and native session generation; audio/restricted/destroying service
states are excluded. The service retains the active catalogue context in
memory rather than decrypting a persisted descriptor during attachment.
Restoration constructs a MediaItem with the saved stable key, and ordinary
source reuse distinguishes catalogue episodes even when their URLs match.
Watch effects include the catalogue context, reject disposed binding callbacks,
and write progress only for the matching active video. In-process native
handoff metadata and the quality picker also check session generation, so a
same-account sign-in replacement cannot reuse old metadata or an old grant.

Exact PlaybackIdentityGate.kt Git blob
6e1aa1dcd97ca9d2c6c7af1c07bbce66a9da2773 was reconstructed and hash-verified;
the first compiler invocation timed out, the retry using local kotlinc 1.9.0
compiled and passed 10,368 Boolean/identity combinations plus four explicit
regressions. Four JUnit cases authored, not executed as JUnit. The standalone
predicate test does not execute service/Compose/Media3 integration. No full
Android compilation or actual device transition test. Same-source overlapping
UI hosts, delayed external resolver completion, episode-specific service
resume checkpoints, and native HLS transport cancellation still need review.
No production changes, schema changes, dependencies, deployment, APK or CI.
