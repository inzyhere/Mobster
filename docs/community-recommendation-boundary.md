# Community recommendation boundary (disabled foundation)

The item-to-item collaborative ranker is optional. Existing feed calls do not
supply the community graph, so production ordering and data collection are
unchanged until an explicit rollout.

## Input contract
- A separate, explicit opt-in to collective recommendation learning is required;
  private account-sync consent is not sufficient.
- Use trusted, currently public, eligible catalogue IDs and deduplicated positive
  selections per consenting account. No private URLs, search terms, titles,
  inferred sensitive cohorts or raw synced-history exports.
- Rebuild from a current consent/eligibility snapshot. On withdrawal or content
  restriction, discard stale snapshots before further serving.

## Ranking contract
- At most 20 selected items per contributor, 20 neighbors per item and five
  recent positive seed items per request.
- Suppress item pairs with fewer than 20 distinct contributors. This is a
  minimum-support heuristic, not a differential privacy guarantee.
- Apply a bounded additive boost (at most 0.35, scaled by personalization strength)
  to candidates already authorized by the feed repository. Do not return graph
  edges, exact counts or contributor identities to API clients.
- Disabled personalization, missing graph or unavailable current public
  eligibility must preserve existing ranking.

## Before activation
Implement separate consent and withdrawal controls, bounded snapshot storage and
rebuild scheduling, abuse resistance, review of aggregate inference risks,
retention/deletion policies and operational metrics. Validate chronology,
candidate coverage, offline ranking quality and runtime cost with synthetic
fixtures before allowing production traffic. Do not introduce new production
schema or cloud jobs without approval.

This foundation covers native catalogue item similarity, not cross-provider
collaborative filtering or a deployed two-tower neural model.
