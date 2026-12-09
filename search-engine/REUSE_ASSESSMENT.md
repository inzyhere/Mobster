# Mobster Search: Open-Source Reuse Assessment

**Branch:** `feature/mobster-discovery-feed`  
**Assessment date:** 2026-12-09  
**Decision:** reuse-first; preserve Mobster's API and safety boundaries. First adopted upstream component: Mozilla Public Suffix List support via the MIT-licensed `psl` crate.

This assessment is a source-selection checkpoint, not a claim that any candidate has been integrated or tested.

## What Mobster already has

The current Rust node already contains a Tantivy index, WARC archive/replay, SQLite crawl frontier, DNS-pinned HTTP fetcher, robots policy, redirect validation, URL/SSRF checks, a loopback search API, and signed peer-search federation. Replacing the entire node with another project would discard working Mobster-specific behavior and create a large compatibility migration.

The target is therefore **selective reuse of proven components**, not an unconditional repository transplant.

## Candidate comparison

| Project | Relevant capability | License | Fit and decision |
|---|---|---|---|
| [mycel](https://github.com/splch/mycel) | Complete Rust crawler, WARC store, Tantivy index, SQLite state, ranking, Common Crawl bootstrap, peer federation and WARC shard sync | AGPL-3.0-only | Closest architectural match. Strong candidate for deeper code-level comparison and selective adoption. Any copied/derived server code carries AGPL obligations; do not merge source until the repository's licensing and source-publication obligations are made explicit. Its API, database schema, node identity and wire protocol are not drop-in compatible. |
| [Spider](https://github.com/spider-rs/spider) | Rust crawler library; streaming pages, concurrency, crawl depth/delay and robots support | MIT | Best permissively licensed crawler candidate. Evaluate as a crawler adapter, not as a replacement for Mobster's frontier, archive or index. Must prove that its fetch path can preserve Mobster's DNS pinning, private-address/SSRF protections, redirect policy, per-origin politeness and bounded resource limits before production use. |
| [YaCy](https://github.com/yacy/yacy_search_server) | Complete peer-to-peer web search engine and crawler | GPL-2.0-or-later with some LGPL components | Functionally relevant but Java-based and a substantial architecture/API mismatch. Keep as a behavior and operations reference; not the first integration target. |
| [SearXNG](https://github.com/searxng/searxng) | Metasearch aggregation across upstream search services | AGPL-3.0 | Not a fit for Mobster's independent web index requirement. It aggregates external engines and must not be represented as Mobster's own crawler/index. |
| [Apache Nutch](https://nutch.apache.org/) | Mature extensible web crawler and indexing ecosystem | Apache-2.0 | Permissive, but Java plus Hadoop/Solr-oriented integration adds substantial runtime and operational complexity compared with the existing Rust node. |

## Initial technical decision

1. **Do not replace the current node wholesale.** Its Mobster-specific URL safety, WARC replay, index API and signed peer protocol are valuable and already implemented.
2. **Reuse Spider's small `psl` dependency, not its crawler fetch path.** Mobster now groups result hosts by registrable publisher domain using Mozilla's Public Suffix List. This fixes subdomain-based diversity loopholes (for example, `www.example.co.uk` and `blog.example.co.uk`) without changing result scoring or stored index schema. The crate is MIT licensed and is the same PSL dependency used by Spider. Spider's crawler itself remains unadopted: its own HTTP client/DNS behavior must not bypass Mobster's pinned fetcher and URL safety boundary.
3. **Use mycel as the full-stack reference and possible AGPL donor.** Prioritize its Common Crawl bootstrap, host-graph ranking, WARC shard transfer/recovery, disk accounting and operator controls. Reuse source only with the AGPL consequences understood and preserved.
4. **Keep Mobster's public API stable.** Any adopted component must sit behind the existing Mobster API or a versioned adapter. Android should not become coupled to an upstream project's private data model.
5. **Retain security controls even if an upstream library has similar features.** Verify SSRF/DNS rebinding, redirect downgrade, robots semantics, decompression/body limits, archive integrity, peer authentication and resource quotas at the integration boundary.
6. **No fake completeness.** A crawler library is not a populated global index; a metasearch adapter is not an independent index; federation code is not a live volunteer network.

## Integration gates

Before adopting any further source or dependency:

- Verify the exact upstream commit, release, license and transitive licenses.
- Identify the precise modules and behaviors to replace; document what remains Mobster-owned.
- Confirm Android/server API compatibility and Rust toolchain/dependency compatibility.
- Preserve existing data or provide an explicit, reversible migration path.
- Keep upstream attribution and required license notices.
- Do not claim a successful integration until the source is reviewed and the relevant build/runtime behavior is actually verified.

## Upstream references

- mycel README and architecture: https://github.com/splch/mycel
- mycel license: https://github.com/splch/mycel/blob/main/LICENSE
- Spider README and MIT license: https://github.com/spider-rs/spider
- YaCy repository and license notes: https://github.com/yacy/yacy_search_server
- SearXNG repository and license: https://github.com/searxng/searxng
- Apache Nutch: https://nutch.apache.org/
