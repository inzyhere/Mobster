# Cross-platform recommendation serving

The native catalogue already exposes the authenticated or guest-session
`GET /feed` contract. Android, Web and iOS can consume the same ranked page:
send the original X-Feed-Session and nextCursor for subsequent pages.
Current surfaces include home, shorts, topic, creator and music.

The API uses the existing signed, account/session/surface/query-scoped keyset
cursor and server-hydrated candidate eligibility. Requests can reach separate
workers configured with the same cursor secret and PostgreSQL database.
No in-memory worker affinity is required for this native feed.

## This phase
- The server ranker applies the same portable multi-objective outcome scorer
  as Android. The modules are mirrored with a source-parity regression test;
  the remaining ranker implementations are not identical.
- Native feed exposure registration uses one bounded PostgreSQL upsert per
  nonempty page, rather than a query per ranked item.
- Each native ranked feed item now carries a public rankingContext containing
  rankerVersion and surface only. No score, private history, or model weights
  are exposed. Existing pagination and eligibility rules are unchanged.

## Scope and next steps
This is an incremental serving improvement, not a deployed distributed
retrieval cluster. Home, Shorts and Music now retrieve a bounded candidate window of up to three
requested pages, capped at 80 items. The signed cursor carries compact pending
UUIDs and the original chronological boundary. Every continuation queries
current eligibility again; unserved eligible candidates remain available before
the cursor advances. Topic and creator feeds retain the normal page window.
The initial candidate pool remains recency-bounded, not an ANN index.
Client discovery, neural retrieval and live ranking retain their existing paths.
Before enabling distributed vector retrieval, measure candidate recall, database
cost and latency; preserve the zero-budget baseline and avoid adding paid
infrastructure or schema changes without approval.

## Android ranking hot-path optimization

The experimental two-tower fit is no longer synchronous in live topic retrieval
or ranking. A single daemon worker accepts one bounded snapshot at a time;
there is no training queue. The live request immediately falls back to the
existing ranker when the matching model is unavailable. Four exact hashed
feature snapshots, including rejected fits, can be cached in memory. Different
feedback snapshots do not reuse each other's models. Explicit offline evaluation
continues to train synchronously for reproducibility. The cache invalidation
primitive discards completed results and rejects results from in-flight work
started before invalidation; it is not yet wired to every account/history action.

The ranking request now precomputes seen IDs, query terms, preferred languages
and topic weights. The older adaptive pairwise fit remains synchronous when
new feedback warrants a rebuild. Provider/network latency, CPU contention,
model latency and end-to-end feed performance still need device benchmarks.
No worker service, database migration or production change is required.

## Time-aware personalization

Android and backend share a temporal interest residual: two-hour recent and
30-day enduring half-lives, weighted 65/35 and bounded by saturation. It uses
existing feedback timestamps; no new session identifiers, telemetry or storage.
Home and Shorts transfer evidence at 25% weight in this component; Music and
other surfaces remain separate in the temporal component. Explicit rejection
and dislike override passive consumption in the collapsed training examples.
Undo events reverse their respective feedback slots. Dynamic Android topic
chips use elapsed-time decay and a bounded temporal residual. This approximates
session interests from timestamps; it is not a dedicated session sequence model.
Existing ranking features remain active, so the entire engine is not governed
solely by these half-lives. Initial coefficients are heuristic and need
replay evaluation and real-device validation before release.

## Controlled exploration

The portable re-ranker penalizes recent title/topic redundancy over the last
eight selected items. On generic Home, Shorts and Music, every fifth position
is an opportunity to choose a fresh, less familiar candidate within two score
units of the baseline choice, looking ahead at most 24 candidates. This is an
opportunity, not a mandatory quota. Seen items, negative-interest terms and
recently repeated creators/topics cannot win the exploration slot. Explicit
queries and non-discovery surfaces do not use the new policy; disabling
personalization disables exploration. The original eligibility and block checks
remain in place. This is a deterministic diversity heuristic, not a learned
bandit, and applies per ranking batch rather than across an entire session.
Initial coefficients require offline evaluation and device validation.

## Adaptive exploration

A per-surface beta-UCB-style reward estimate uses the existing bounded,
recency-weighted collapsed examples. Lexical topic arms have a neutral prior;
positive/negative weak labels update separate counts. The mean and uncertainty
produce a residual capped at ±0.6 score units, used only in guarded exploration
slots. No extra telemetry, persistent user-arm table or production schema is
required. Existing query, block, novelty and relevance gates remain active.
This is observational reward estimation, not an unbiased contextual bandit:
actual exposure attribution and action propensities are still required for
causal online evaluation. Coefficients are uncalibrated until replay tests.

## Session-sequence ranking

A portable first-order transition model learns directed lexical relationships
between distinct, sufficiently consumed media items on each surface. It uses
existing timestamped playback events, a 30-minute inactivity boundary, seven-day
transition half-life and a bounded score bonus of 0.7. Repeated progress ticks
cannot manufacture transitions; explicit negative feedback breaks the positive
sequence. Only unfiltered Home, Shorts and Music use the new component, and
only with personalization enabled. No new telemetry or stored session identity
is introduced. Repeated visits to the same item collapse to its first qualified
consumption in the bounded history, so this is not a complete session sequence
log or a neural next-item predictor. Validate ranking quality and latency before
release.
