# Optional recommendation ANN index (rehearsal only)

The existing PostgreSQL database can host a pgvector HNSW cosine index. No new
paid vector service or embedding API is required. Storage and compute still
consume the existing plan's quotas; capacity and latency are not measured.

- Optional schema: `backend/optional_schema/recommendation_vectors_v1.sql`.
  Deliberately outside the required migration sequence, without modifying required migration history.
- Indexer: `mobster.recommendation.vector_index.refresh_batch` and
  `prune_batch`. Caller manages transactions and repeats keyset passes.
- Query encoder: deterministic 128-dimensional hashed lexical title vectors.
  Up to three distinct query vectors are ephemeral and based on trusted positive/negative examples. Negative examples suppress related clusters; they do not create a retrieval direction.
  No user vector is persisted; no private titles or search terms are indexed.
- Retrieval: `recall_ids` returns up to 80 internal candidate IDs using cosine
  distance. Current public catalogue eligibility, freshness, account blocks,
  explicit negative feedback and surface constraints are checked at query time.
- HNSW is approximate; filtered recall may return fewer candidates than requested.
  The current feed remains the fallback.

## Before enabling
Apply optional schema on an approved rehearsal branch, verify extension/version,
measure index build and storage, compare approximate with exact recall and run
EXPLAIN ANALYZE on representative eligible queries. Verify deletion and
visibility changes, then connect ANN to the existing feed window with a bounded
dedup ledger across windows (global ANN IDs cannot simply be inserted into a
chronological cursor without risking repeats). Recheck full feed eligibility
before serving and preserve the baseline on failure. No production rollout,
migration, indexing job or feed integration is performed by this change.

## Hybrid recall integration (disabled by default)

`MOBSTER_HYBRID_RECALL_ENABLED=true` enables first-window topic supplementation
on unfiltered native Home, Shorts and Music. `MOBSTER_ANN_ENABLED=true` additionally
requires the optional pgvector schema and populated index. Both default off.
At most 12 supplemental IDs are blended into a window of at most 80 items.
The normal repository rehydrates candidates, checks all eligibility rules and
ranks the combined pool. A signed cursor ledger excludes injected IDs from later
chronological windows. Pending supplements retain strict public eligibility.
Optional retrieval failures roll back to a savepoint and leave the baseline
transaction usable. The community lane accepts a separately consented internal
graph but the repository does not supply one yet. No activation, schema application,
index backfill or live benchmark has been performed.

## Multi-interest recall checkpoint

The existing 128-dimensional lexical index and first-window ledger remain the only recommendation ANN store and supplement path. Up to three recent positive clusters are queried at eight IDs each, with a provisional cosine similarity floor of 0.20. Distinct interests are not averaged into a single direction. Topic and ANN lanes share account-block/explicit-negative filtering before LIMIT; blocked examples can contribute negative evidence only. ANN failure is isolated with a nested savepoint so the topic lane remains available. The outer 12-ID supplement and 80-row ranked-window caps remain unchanged. No schema change or flag activation. Thresholds, pgvector query plans, recall quality and actual latency require rehearsal; these lexical embeddings are not pretrained semantic understanding. Existing optional multilingual E5 video-search index remains separate and unchanged because it indexes a different document corpus and serves a different purpose.
