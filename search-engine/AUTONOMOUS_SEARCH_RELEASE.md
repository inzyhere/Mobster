# Autonomous video search release gate

The current repair reuses the existing search gateway, PostgreSQL index and
demand worker. It sends a bounded, submitted search phrase (not account
identity/history) to discovery providers. Private markers and unrelated numeric
identifiers remain rejected; the filter is heuristic, not a privacy guarantee.
Disclose external query processing to users before enabling in production.

PeerTube is an initial automatic-admission lane: Sepia provides candidate
metadata, then the original instance's public API must independently confirm
identity, local/public/published status, eligible open license, non-NSFW flag,
duration and thumbnail. DNS-pinned HTTPS, robots rules, no redirects and
existing bounds remain enforced. These are provider-screening signals, not
human content review or proof of family suitability. The existing general
projection admits this distinct 24-hour evidence class; operator decisions
and origin revocation take precedence. Product safety review of this evidence
policy is required before deployment. No stream or download grants are issued.

Other discovery providers (including Google where authorized) still supply
hints; their automatic publisher eligibility and indexing are not finished.
Google full-index access is not provided by an indexing API. No paid
provider is enabled by this change. Existing disabled crawler origins remain
disabled; no blanket enable or manual index seed is applied.

On an empty first page the gateway allows a bounded three-second wait for
discovery then rereads committed eligible records; cache hits do not wait.
Longer discovery remains asynchronous within the backend. Progressive Android
refresh behavior and real response latency still require end-to-end testing.

Release: run full backend and disposable PostgreSQL tests, verify migration
090 against rehearsal and production ledger, review external query privacy
and provider safety policy, verify real public search results using
verify_live_video_search.py, then merge/deploy. Nonempty structural results
alone do not prove relevance, availability or rights. Do not deploy merely
because HTTP status is 200. No APK build, GitHub Actions or paid service.
