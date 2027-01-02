# Optional recommendation ANN index (rehearsal only)

The existing PostgreSQL database can host a pgvector HNSW cosine index. No new
paid vector service or embedding API is required. Storage and compute still
consume the existing plan's quotas; capacity and latency are not measured.

- Optional schema: `backend/optional_schema/recommendation_vectors_v1.sql`.
  Deliberately outside the required migration sequence, which stays at v40.
- Indexer: `mobster.recommendation.vector_index.refresh_batch` and
  `prune_batch`. Caller manages transactions and repeats keyset passes.
- Query encoder: deterministic 128-dimensional hashed lexical title vectors.
  Query vectors are ephemeral and based on trusted positive/negative examples.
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
