# Global video search: difficult natural-language challenge

This is a predeclared live sample, not a curated exact-title benchmark.
See [the fixed 12-query fixture](../search-engine/fixtures/video-search-adversarial-20261229.json).
It intentionally includes long, misspelled, colloquial, multilingual and
multi-attribute requests. Returned metadata is inspected for topical evidence;
no videos or other media are fetched. No assertion is made about the exhaustive
number of relevant videos on the public internet.

## Before changes (01:26–01:30 UTC, December 29)

All twelve first-page submitted searches and all twelve delayed, read-only
refreshes returned HTTP 200 with zero visible result rows. Five were marked
limited because the outbound phrase eligibility gate rejected them even before
provider dispatch: A01 (Romanized Hindi "me"), A02 and A06 (10-token ceiling),
A05 ("near" and token ceiling), A07 (16mm film notation). The seven others
were marked discovering or partial; provider logs showed real search
candidates being queued, but no responsive visible matches in this window.
This invalidates the earlier four straightforward queries as a general
coverage assessment.

Representative exact query text and intended subject:

| ID | Query style | Intended content |
|---|---|---|
| A01 | Romanized Hindi | Morning fog walk at Nanded Godavari/Hazur Sahib ghat |
| A02 | Broken Hinglish | JS async map returns promises, implementation explanation |
| A03 | Tamil | Drawing water from an old village well |
| A04 | Fragmented | Rain from inside a Mumbai local train |
| A05 | Misspellings | Moon horizon illusion, camera/eye comparison |
| A06 | Hindi | Thread tangling under fabric in old sewing machine |
| A07 | Numerical film format | Vintage typewriter mechanism footage |
| A08 | Multiple constraints | TalkBack gesture-based contact creation |
| A09 | Local cuisine | Bahia tapioca/beiju vendor close-up |
| A10 | Technical troubleshooting | Kotlin callbackFlow listener cleanup on rotation |
| A11 | Detailed scene | Slow motion frog jumping on wet leaves |
| A12 | Negated condition | Coin conservator removing dirt without polishing |

## Corrective implementation

- Bounded up to 18 query tokens within the existing 100-character upstream
  limit, distinguish explicit personal proximity from a public physical
  relation, normalize a clearly Romanized Hindi locative particle, accept
  documented film-format notation, and allow trailing question punctuation.
  Keep private/contact markers, URLs, ambiguous numeric IDs, and personal
  proximity local; never attach actual location or account context.
- Compact colloquial grammar locally only for ordinary long phrases. Preserve
  the subject nouns, verbs, negation, explicit numbers/episode/full intent,
  and original query. Use the compact complete concept groups in the public
  title/verified publisher description lane. Original exact matches remain
  stronger; compact all-concept matches can be ranked below exact matches.
- Add at most two locally computed, high-confidence one-edit alternatives in a
  long English compact query. Preserve literal tokens and all other subjects;
  do not infer corrections for the leading subject or romanized/mixed-script
  phrases. No arbitrary dictionary expansion or external typo service.
- For catalogue-only providers, one distinct multi-concept candidate probe
  may retain four to six informative terms of longer ordinary Latin phrases.
  The broad web provider query retains the complete compact intent.
  No extra outbound variants, requests or provider quotas. Verify every
  candidate independently, rank against the original intent, never claim
  near matches are exact or weakened provider hints are videos.
- Structured, negative-constraint catalogue queries and mixed scripts are
  kept literal. These changes are not an unrestricted language model,
  unrestricted typo correction system or Google-scale index.

The live test is repeatable with the fixture but results will be time-varying
and prior observations make retests non-independent. Zero results on any case
are counted as failures, not hidden behind provider counts.

## After PR 320 (01:39–01:44 UTC)

Deployment `dep-dcpgtnjtqb8s73aqkjgg` was live and API health/readiness
returned 200. Repeated the 12 cases and separately preregistered [four
unseen holdout queries](../search-engine/fixtures/video-search-adversarial-holdout-20261229.json)
before the live retest.

- First pages: 16 submitted cases, 15 HTTP 200 empty results, one HTTP 503
  (A01). Zero nonempty.
- Delayed read-only refresh: 16 HTTP 200, all empty. Zero nonempty.
- None of the refreshed cases reported the old `limited` gate state; all
  were partial. The substantive twelve queries and four unseen holdouts
  were still unsuccessful. Do not count recovered eligibility as returned
  relevant videos.
- Independent public web metadata search shows videos on the JavaScript
  async mapping and Hindi sewing-machine subjects exist. The issue is
  retrieval and verified coverage, not impossible human requests. Those
  independent results were not seeded into Mobster's benchmark.

During the investigation a read-only production snapshot counted 81 active
query-linked watch candidates, with 69 untried and 41 untried HTML-publisher
links already beyond the 20-second polling deadline. The scheduler formerly
retained deferred priority only for metadata-only publishers. Extend the
existing priority and pending-wake calculation to all untried permitted
public watch candidates while their demand is actually active. Keep the
source/job due time, lease, retries, access policy, query expiry, background
work and strict view unchanged. Do not prioritize failed or expired jobs.
The new SQL plan parsed against production with read-only EXPLAIN; no
publisher wait or database data was overwritten.

This is an operational correction, not a claim that coverage or any specific
query has improved. The full observed challenge still failed after PR 320.

## After verification-priority PR 321

Deployment `dep-dcph1gtckfvc73bp3qh0` was live. Four targeted repeats
(A02, A06, A09, H04) still returned zero videos initially and after a longer
65-second wait following the last submission. Two initial requests returned
503 and 502 respectively; all four refreshes returned HTTP 200, zero videos.
A read-only Render event confirmed the instance restarted at 01:48:20 UTC
because its HTTP health check exceeded the platform's five-second timeout.
Logs showed a single Gunicorn synchronous worker serving the API. A slow
search can block the otherwise lightweight health request.

Mitigate the independently reproduced serving bottleneck by keeping one
worker process and using four bounded gthread request threads on the same
free instance. No increase in search provider parallelism or paid resources.
The loopback-only synthetic seven-second request fixture demonstrated that
the single sync worker timed out on a concurrent health request after two
seconds while four gthread threads served it with HTTP 200 in ~2 ms. This
isolates one cause of health-check blocking, not a production load benchmark
or a guarantee against CPU, database, networking or memory contention.

The hard-search challenge remains failed. A durable improvement requires
more independent public-video coverage and semantic intent evidence, not
merely additional stop words, typo aliases, superficial result counts or
repeatedly resubmitting the same query.
