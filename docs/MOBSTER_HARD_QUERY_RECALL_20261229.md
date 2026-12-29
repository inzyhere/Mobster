# Hard-query recall repair (29 December 2026)

Previous adversarial test: 0/12 before repairs, 0/16 after grammar changes, and
0/4 after scheduler changes. More indexed domains did not prove search recall.

## Evidence

Production logs showed many received/queued URL hints but zero direct
admissions in the sampled lookup batches. The Dailymotion publisher catalogue
itself responds to documented public metadata queries; a real probe returned
public/published video metadata, duration and thumbnail, with
`Cache-Control: public, max-age=900`. The old metasearch adapter discarded
these fields and queued another watch-page verification. The direct API probe
was not a universal solution: the mixed Hindi sewing-machine query produced
zero results, and the literal JavaScript query returned noisy results.
The broad web sources are also intermittent: an isolated Firecrawl probe
returned 403 and a Tavily keyless feasibility probe returned 429; neither was
retried or substituted as a quota bypass.

References:
- [Dailymotion public REST API](https://developers.dailymotion.com/v0/reference/perform-an-api-call)
- [Dailymotion video fields](https://developers.dailymotion.com/v0/reference/video-fields)
- [Firecrawl search](https://docs.firecrawl.dev/features/search)
- [Tavily keyless API limits](https://docs.tavily.com/documentation/keyless)
- [Brave video search](https://api-dashboard.search.brave.com/documentation/services/video-search)
  (requires a subscription key; no paid account activated).

## Changes

- Optional public-only direct Dailymotion catalogue, replacing the existing
  Dailymotion + Sepia metasearch with the same official publisher catalogue
  endpoints, not duplicated calls. Still use other existing web providers.
  Requires the existing `searxng` grant and explicit backend feature flag
  `MOBSTER_DAILYMOTION_DIRECT_ENABLED=true`.
- Require canonical public video ID, published/non-password status, unrestricted
  geography, VOD, duration and publisher-owned CDN thumbnail. Source-page
  result only. No stream URL, playback, media download, or protected data.
- Only cache publisher responses explicitly marked public, for no more than
  the declared HTTP shared-cache age and a two-minute process-local bound.
  HMAC query keys, bounded row count, no durable API result storage. Every
  recall rechecks publisher opt-outs and explicit blocked/restricted reviews.
- For long ordinary Latin-script descriptive queries, a conservative related
  lane uses publisher title and description, multiple informative anchors,
  predictable plural alternatives and original intent. The response labels
  these as `match_quality=related`. No number, episode, full-work, negation,
  CJK or explicit quotation relaxation. Promotional results are excluded
  where not requested; short queries retain the existing strict behavior.
  PostgreSQL GIN-compatible anchor predicates nominate candidates, and the
  common ranker checks them again. No guarantee of exact scene or fact match.
- Reuse the initial DB checkout for discovery reservation and lexical read;
  the reservation commits before asynchronous dispatch. Keep a bounded
  deadline for a second read rather than discard a completed initial read.
- No APK, schema migration, extra server, new paid provider or CI workflow.
  Existing public metadata-only search policy preserved.

## Preregistered unseen queries

The following six queries were recorded before the changes were deployed.
Score strict and related results separately; a result count alone is not a pass.

- R01: car windshield wipers judder after replacing rubber blades why (diagnose judder after replacement)
- R02: python pandas groupby missing values disappear when aggregate sum (pandas groupby missing values and sum)
- R03: pune shaniwar wada old walking tour monsoon afternoon umbrella (Shaniwar Wada walking footage in monsoon)
- R04: guitar fret buzz only open second string repair hindi (open second string fret buzz repair, preferably Hindi)
- R05: पुराने प्रेशर कुकर की सीटी में भाप क्यों नहीं निकलती (Hindi pressure cooker steam troubleshooting)
- R06: closeup clay pot spinning traditional pottery wheel water hands (actual traditional pottery wheel hands and clay footage)
