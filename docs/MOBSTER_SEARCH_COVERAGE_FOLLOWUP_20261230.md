# Global search coverage follow-up (29–30 December 2026)

Baseline: PR #347, deployed search-only commit 9bf70e36 at 17:54 UTC on 29 Dec.
The 10-page production audit measured a 12-query sample, not universal recall.

## Corrections

- A response with a full direct-watch overflow could still exclude every new ordinary publisher page indefinitely. Preserve the initial shortlist, then rotate unqueued distinct-host direct **and** ordinary page leads into the existing 24-slot window. Fill remaining space with unqueued direct leads and eventually revisit eligible queued leads. No change in upstream request budget, eight-new-origin registration budget, robots, source opt-outs, or evidence requirements.
- A temporary catalogue or index failure during signed continuation is not expiry or withdrawal. Fail that retrieval lane rather than silently consuming its pending live identities.
- Emit aggregate host counts at provider receipt, shortlist, candidate admission and display (top five and page). No query text, account, URL or publisher hostname in the new coverage events. Counts are response-window measurements, not unique publisher ownership or global recall.
- Add 100 predeclared long-tail/multilingual queries across ten language groups, with no invented relevance labels. The existing offline index evaluation now calculates normalized domain counts at top five and median latency. A human-judged, fresh/cold/warm live evaluation at 0/25/90 seconds is still required, separately from index-only evaluation. Do not treat missing judgments as negative.
- Existing backend PR CI provisions local PostgreSQL so real frontier regression cases cannot silently skip for lack of a database. No APK workflow or automatic production deploy changes.

## Verification and deployment

The fixture uses synthetic URLs only. Tests distinguish candidates from indexed video rows and assert all fixed-fixture direct and ordinary leads eventually enter the queue on repeated bounded submissions, with blocked sources excluded. A signed cursor replay with a temporary recall error can retry the same cursor without losing its remaining verified result. Physical playback is outside scope.

Production is on the earlier isolated revision. Keep the full canonical branch distinct from an isolated search-only deployment (production schema 120 vs canonical 121). Do not exceed the free transfer quota, add paid resources, or perform bulk live testing while the quota is exceeded. Rehearse real PG CI, then apply the search patch to the current deployed base before deploying only when quota/health allow. Record measured before/after, not a claim that every internet domain appears.
