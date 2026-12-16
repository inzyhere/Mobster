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

## Owner-mandated implementation order

1. Replace manual per-publisher admission bottlenecks with automated policy-based eligibility.
2. Trigger live discovery when local coverage is insufficient.
3. Return verified results progressively while indexing eligible public video metadata concurrently.
4. Integrate authorized public discovery sources (Google where sustainable authorized access exists, public video APIs, Common Crawl and public publisher data) within hard zero-cost limits.
5. Verify actual relevant video results and failure paths, not just HTTP 200.
6. Verify schema against rehearsal and production, merge the tested PR into the canonical branch, then deploy and verify production.

No manual indexing or hardcoded query-specific seeds; no duplicate search engine.
No paid services, GitHub Actions or APK build during this repair.
Google Custom Search JSON API is scheduled to discontinue January 1, 2027
(https://developers.google.com/custom-search/v1/overview). Do not make it a
required service or claim access to Google's complete index.

## Evidence and commit discipline

Before each change inspect canonical source, relevant docs, logs and schema.
Use the existing PR and avoid unrelated or overlapping changes. Each commit
must describe what actually changed; distinguish source implementation,
static checks, executed tests, integration verification and deployed behavior.
Never invent commit IDs, counts, successful tests, database writes, live
results, provider access or deployment status. Record exact commands/checks
and observed failures; mark unexecuted tests explicitly. Do not call search
fixed until representative real queries return relevant verified results.
Never claim a background task continued when no task was running.

## Discovery URL correctness checkpoint

The web provider adapter previously rejected standard YouTube watch URLs
because the frontier rejected every query string. Normalize watch, short and
short-link identities, remove known tracking keys, reject duplicate IDs,
playlist/search navigation and arbitrary parameters. These are discovery
hints only; no provider permission or safety decision is granted.

Verification: the new canonicalization module was copied into an isolated
Python environment and its Git blob hash matched the repository:
acea22562f58dc6554a04c2d425d070291191d0c.
19 direct assertions passed (six accepted and thirteen rejected inputs).
Full integration tests were added but not executed. A direct git ls-remote
attempt failed with "Could not resolve host: github.com".
No live Google or publisher retrieval, migration, merge or deploy was run.

## Public watch-page automatic metadata checkpoint

Google, Brave and Tavily hints now have a bounded direct validation path
using the existing watch observer (robots, DNS pinning, HTTPS, no redirect,
primary video metadata and free-access requirements). The video must carry
an explicit recognized Creative Commons reuse declaration. Such a declaration
is publisher-supplied evidence, not independent proof of ownership.
Recheck relevance on the observed title. At most two web candidates are
attempted per demand, and only a current demand lease can commit metadata.

An eligible new publisher's metadata can be indexed without a manual crawler
grant. Unknown origins are not automatically trusted as editorial authorities.
No general-audience review is created, existing reviewed records are preserved,
disabled origins remain disabled. The production safe-only serving view therefore
does not expose these unreviewed records. Automatic general-audience admission,
renewal, provider availability and real query coverage remain unresolved.

Executed in this checkpoint: both new persistence SQL statements were planned
using EXPLAIN against Neon rehearsal; no rows were written. View column order
was read and matches migration 090's proposed projection. Direct git ls-remote
failed with "Could not resolve host: github.com". Regression tests were added
but not executed. No production mutation, migration application, merge or deploy.

## Provider evidence renewal checkpoint

Previously admitted PeerTube metadata expires after 24 hours; demand-only
refresh could leave results unavailable after that interval. The existing
maintenance executor now schedules bounded renewal using the original
same-origin API identity. Existing shared provider budgets coordinate a
global one-per-minute attempt and a per-item two-hour cooldown. Failed
verification never extends admission, and an observation/decision change
during network fetch prevents a stale renewal from committing. The shortlist
excludes disabled origins and recently attempted records. This initial
capacity is intentionally limited and is not a large-scale refresh guarantee.

Discovery also reranks independently observed PeerTube titles, and active
discovery is marked partial in the response. Unreviewed generic web metadata
remains outside the public general-audience projection; no universal
automatic safety classifier or Google provider access was established.

Executed verification: git ls-remote failed with DNS resolution error;
all five renewal SQL statements passed read-only EXPLAIN on rehearsal.
Regression tests for identity, renewal expiry and cooldown were added, not run.
No migrations, production writes, deployment or APK build were performed.
