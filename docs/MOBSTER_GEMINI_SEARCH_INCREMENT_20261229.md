# Global video search implementation checkpoint

## December 29: Gemini architecture implementation, first verified increment

- Global discovery remains primary; no publisher-specific result quotas. The
  existing actual FreeSerp endpoint is freeserp.ai (not the unrelated .com
  rank tracker). SearXNG, Firecrawl and Internet Archive remain independent.
- Rotate eligible origins by the durable next-allowed timestamp within live
  priority/retry order. This is not a new deficit-counter scheduler. Set-based
  backlog/candidate nomination avoids repeated scans per origin. Production
  read-only EXPLAIN estimated the adapted query at ~9,794 cost units, versus
  ~7.5M for the preliminary correlated query (estimates, not elapsed time).
- Prioritize legacy documents as verification hints, never as immediately
  searchable proof. Preserve disabled origins, explicit denials, publisher
  pacing, retry deadlines and reviewed items. No migration or bulk promotion.
- Commons uses the official MediaWiki video catalogue API, a separate paced
  opt-in lane, with bounded metadata, no media downloads and independently
  validated File identities. Initial external request was temporarily busy;
  fixture tests are not proof of live coverage. Public provider notice must
  list Commons before activation. Roll back via
  MOBSTER_WIKIMEDIA_DISCOVERY_ENABLED=false (unless explicitly granted).
- Add explicit Indic aliases locally; do not send additional user phrases
  upstream. Preserve existing pre-page ranking and signed cursor contract.
  Reciprocal rank fusion across larger pools and durable keyset pagination
  remain follow-up evaluation items, not completed features.
- Optional authorized yt-dlp JSON metadata exports can be parsed offline with
  python -m mobster.video_tool_metadata <export.json> (dry run). Explicit
  --apply queues bounded public watch hints on a configured database; no
  stream URL, media, cookie, extractor invocation or direct admission.
  This complements the existing app extractor; it is not web-scale discovery.
- Per-provider received, matched, queued and admitted counts are logged without
  query content. Production quality needs actual first-page and refresh
  measurements, domain diversity and successful publisher verification,
  not just index size. In this change only the existing schema is used;
  existing public search wrapper and APK contract remain compatible.


### Live checkpoint and local capacity repair

Render deployment `dep-dcpg6tcs728c73c37ae0` became live at
00:50:08 UTC with a healthy and ready API. The web wrapper change has also
been deployed; no Android build or GitHub Actions dispatch was necessary.

A small sequential sample of four previously tested phrases returned:

| Query | Initial results | Refresh results | Initial latency (s) |
|---|---:|---:|---:|
| JavaScript promises Hindi tutorial | 1 | 2 | 2.75 |
| James Webb telescope documentary | 0 | 0 | 9.90 |
| Nanded historical places travel video | 0 | 0 | 9.41 |
| Brazilian street food documentary | 0 | 0 | 2.98 |

Prior sample: four empty initial and refreshed queries. These are repeat
observations, not a controlled cold-query experiment. Coverage remains poor
(3/4 empty), and initial latency regressed for two phrases. FreeSerp reported
profile fallback and its normal failure backoff took effect. The official
Commons metadata endpoint returned an application-level busy error in the
independent smoke; no retry loop was used. Neither provider can be counted
as a reliable source until live yield is measured.

The dispatcher had a separate confirmed code defect: it advanced the shared
provider budget before attempting to obtain a local network slot. If the slot
was unavailable, no outbound request took place but the provider stayed
unavailable to other searches. Refund only the exact unstarted reservation
when the provider is not in failure backoff. Compare the persisted deadline
to avoid overwriting a new reservation. Do not raise quotas, retry failed
requests or reduce actual upstream pacing. Two focused tests cover the
reservation token and a saturated local slot; PostgreSQL integration remains
skipped locally because Unix socket initialization is blocked.

This is an incremental coverage repair, not a web-scale index. Independently
measure broad providers' live yield, rank candidate fusion against a frozen
judgment set, and evaluate cursor alternatives before changing the API.
