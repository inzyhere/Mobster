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
