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

## Production checkpoint after PR #323

- before: initial nonempty 0/6; median 7.21s, refresh nonempty 0/6; median 2.98s.
- after: initial nonempty 3/6; median 5.52s, refresh nonempty 4/6; median 2.40s.

| ID | Before initial/refresh | After initial/refresh | Qualitative evaluation |
|---|---|---|---|
| R01 | 0 (503) / 0 (200) | 1 (200) / 9 (200) | Product advertising and generic replacement results; FAIL quality |
| R02 | 0 (200) / 0 (200) | 1 (200) / 1 (200) | Useful related GroupBy and aggregation lesson; missing-values issue unverified |
| R03 | 0 (200) / 0 (200) | 0 (200) / 0 (200) | No results |
| R04 | 0 (200) / 0 (200) | 0 (200) / 1 (200) | Useful related Hindi guitar string buzzing troubleshooting; exact second-string case unverified |
| R05 | 0 (200) / 0 (200) | 0 (200) / 0 (200) | No results |
| R06 | 0 (200) / 0 (200) | 1 (200) / 1 (200) | Useful related clay wheel shaping footage; requested water/hands detail unverified |

At this checkpoint zero exact matches were independently established. Three of six queries had useful related results, not full intent matches. R01 surfaced product ads despite the initial weak-match rejection. Do not count it as a success.

## Follow-up quality repair

Reject generic product ads, affiliate/purchase titles and diagnostic results with neither a troubleshooting title nor the rare symptom anchor. Keep explicit shopping intent separate. Archive’s title-only candidate query returned zero frequently; one real public test for clay/pottery/wheel across title and description returned 29 candidate items, including an educational film about clay pottery production. A first broader formulation returned HTTP 400, so keep the final expression factored and bounded. All Archive candidates still require original item metadata and media-type verification; no media files are fetched. Publisher prose is normalized to at most 1024 UTF-8 bytes, excluding HTML/script and pathological words. Tavily usage refusal now records only a fixed non-sensitive reason code; it does not relax free-credit verification.

## Final live checkpoint: PR #324

Render deploy `dep-dcphgdt9fdbs73brcs50` is live on
`0f28866276eb6c8d133c44bb4fdb28cf4b02a30e`. All 16 initial/refresh
requests across six re-tested queries and two newly registered holdouts
returned HTTP 200. The two new holdouts remain empty.

| ID | Final initial / refresh results | Qualitative evaluation |
|---|---|---|
| R01 | 0 / 1 | Eight promotional/weak rows gone; one related streaky-wiper result, not verified judder diagnosis |
| R02 | 1 / 1 | Related Pandas GroupBy aggregations lesson |
| R03 | 0 / 0 | No result |
| R04 | 1 / 1 | Related Hindi guitar buzz troubleshooting (YouTube source-page metadata) |
| R05 | 0 / 0 | No result |
| R06 | 0 / 1 | Related clay wheel shaping footage |
| N01 | 0 / 0 | New: bicycle chain too long after replacing cassette gear change problem |
| N02 | 0 / 0 | New: old newspaper rotary press paper rolls printing factory archive footage |

Four of eight refreshes had some related result; three were clearly useful
related hits by title/metadata assessment. Zero exact full-intent matches
were independently established. This is progress over the 0/6 paired
baseline, **not a passing global coverage benchmark**.

The actual Tavily usage check logged `paygo_zero_unverified`. Official
[free-plan billing documentation](https://help.tavily.com/articles/8298987937-billing-credits-usage-limits)
says the Researcher plan may charge if pay-as-you-go has been enabled.
An ambiguous/null limit cannot safely be treated as disabled. Billing
dashboard account authorization was unavailable, so the free-credit
guard remains closed; no paid search request was made.

## Semantic feasibility experiment (not deployed)

Downloaded the publisher's MIT-licensed
[intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small)
quantized ONNX and tokenizer at explicit model revision
`614241f622f53c4eeff9890bdc4f31cfecc418b3`, verified publisher SHA-256
checksums (118,346,824 and 17,082,730 bytes respectively). Executed the
repository's existing local ONNX encoder on five labeled synthetic
Hindi, Hinglish, Tamil and English query/description triples.
Four of five correct passages ranked first; Tamil failed. These are
calibration fixtures, not discovered video results. Cold peak RSS
551.6 MiB, 2.54 seconds wall, 3.38 CPU seconds. Disabling ORT graph
optimization and memory arena/pattern did not materially reduce peak
RSS (550.9 MiB). The production service has a 512 MiB limit, 0.15 CPU
core and recent actual usage ~227 MiB rising under the test. Therefore
this model is **not safe to activate on the current free instance**.
No optional semantic migration, model deployment or paid compute.

Next dependency: a working, authorized broad web-video metadata
search input with free-only spending confirmed, or materially larger
independent public-video index and an appropriately bounded semantic
runtime. Do not report Google-like coverage on the basis of this
checkpoint's counts, or replace empty results with irrelevant media.

