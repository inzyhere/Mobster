# Recommendation evaluation and experimentation

## Implemented, offline only
- Run `recommendation_engine.evaluate_neural_ranking(cases, k=10)` with the
  same eligible candidate pools, pre-serving profiles and independently
  collected relevance judgments for both rankers.
- Compare the existing ranker with neural residual disabled vs enabled,
  preserving the existing neural holdout gate. No real users are enrolled.
- Report paired condensed NDCG, judged coverage, observed negative rate,
  top-k fill and diagnostic runtime. Unknown judgments remain unknown.
- A review requires 30 paired cases, at least 0.02 mean paired NDCG gain,
  adequate coverage and no material negative-rate or fill regression.
  These initial thresholds are screening heuristics, not statistical
  significance or proof of causal benefit.

## Future live experiment prerequisites
- Separate eligible/consenting enrollment, stable server secret and immutable
  experiment version. Assignment defaults to disabled. Suggested initial
  allocation is 5% challenger, 95% baseline among eligible subjects.
- Record actual visible impressions with exposure IDs, assignment/version,
  surface and position; deduplicate outcomes and attribute only to served
  exposures. Never treat absent feedback as dislike.
- Pre-register primary outcome (satisfaction per eligible exposure),
  guardrails (negative feedback, fill, startup latency, failures, diversity)
  and sample-size/power requirements. Analyze by assigned subject; monitor
  sample-ratio mismatch and delayed outcomes. Use subject-level uncertainty
  estimates and fixed evaluation windows; avoid repeatedly peeking.
- Obtain approval before adding telemetry storage, production schema,
  scheduling, remote assignment or enabling any rollout.
- Retain the incumbent on insufficient data, quality regression or guardrail
  failure. Offline review alone never promotes a model into a live experiment.

No production assignment, event collection, database migration or deployment
is introduced in this phase.
