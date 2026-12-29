# Mobster Video Search

The [guest web beta](https://search.mobster.online/) shipped on
December 27, 2026 IST from [PR 237](https://github.com/inzyhere/Mobster/pull/237)
at `8f06c418`. The existing API was running `4a59eeb6`. The search
page uses the same public index and ranking as the main client.
Videos open on the original publisher's site. New searches can be slow
or empty. A result does not guarantee playback.

On December 27, [PR 243](https://github.com/inzyhere/Mobster/pull/243)
updated the notice in `index.php` to name FreeSerp, Sepia Search and
Internet Archive. The hosted file and public HTML matched `efb474e0`.
The SearXNG integration adds Dailymotion to that disclosure. The December 28
revision also discloses keyless Firecrawl web discovery. Deploy the notice
before enabling the additional search input. While discovery is running or a nonempty first page is partial, the first page
can refresh even with cached matches within its existing poll budget. The
presence of `recheck_after_seconds`, including `null`, permits this bounded
read-only polling; it does not dispatch another upstream query. New verified videos append without replacing
existing result cards, losing focus, or resetting the issued next-page cursor.
While typing a draft, previously submitted results remain visible and existing
requests are cancelled. The suggestion overlay uses the existing local index
only: queries are debounced by 260 ms and do not dispatch external discovery.
Arrow keys, Escape, and the Enter key operate the suggestion list; choosing a
suggestion explicitly submits it. The notice includes optional Wikimedia
Commons metadata discovery when enabled.
Keep the disclosure current with [API discovery settings](../../docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md#public-web-search-on-december-27).

## Deployment

The document root is the `search` directory under the existing site's
`public_html`. DNS points the search host to `mobster.online`. The
subdomain has its own HTTPS certificate. Check the current directory,
DNS, certificate and branch before publishing any update.

- Keep `transport.php` and `gateway.php` in the parent directory.
  Compare them with `web/public` before updating the client.
- Publish the standalone [SearXNG CLI](../../search-engine/searxng_videos.py)
  as plain text at `searxng-videos.txt`. Check that it matches the deployed
  version and that the footer links to the exact upstream revision.
- Publish `.htaccess`, `search.css`, `search.js` and `index.php`
  from this directory. Copy `core.js` and `logo.svg` from
  `web/public/assets` beside them. Publish the entry point last.
  Preserve files already present and check for concurrent changes.
- The guest form sends a same-origin JSON POST without cookies.
  The guest endpoint separately admits a local-only suggestion request
  with kind=suggest and a fixed six-item limit; it returns only titles, never
  the raw upstream rows. Request bodies cannot set pagination, refresh, session,
  or caller-selected upstream options in suggestion mode. Refresh uses the
  existing read-only search mode. No account or browser history is
  required. The page discloses possible query sharing before submission.

## Verification

Run `php web/tests/gateway.test.php`, `node --test web/tests/core.test.mjs`
and `python web/tests/search_beta_smoke.py` from the repository root.
The smoke test uses PHP CLI, Python Playwright and Chromium. Set
`PHPBIN` and `CHROMIUM_BIN` for local binaries if needed.

Gateway tests cover the strict local-only six-item suggestion contract.
Local browser checks at 360 and 1280 pixels exercise suggestions, keyboard
selection, draft preservation, delayed results, existing-card identity/focus
during refresh, video filtering, deduplication, cursor continuation and rate
limits with test responses.

On the public host, HTTP redirected to HTTPS. The HTML and four static
files matched the merged source. The hosting placeholder returned 403.
The main and mobile homepages and the API health and readiness checks
returned 200. Unexpected operations returned 400 and a foreign origin
returned 403.

Live Chromium searches at 360 and 1280 pixels returned four videos
for “cricket highlights”. Mobile refresh retained all four. An exact
title read returned the same first video ID and URL. Search requests
sent no cookies and responses specified `private, no-store`. This was
a warm check. There was no second page to test live. See the
[coverage record](../../docs/MOBSTER_GLOBAL_SEARCH_ROADMAP.md#current-checkpoint-december-27-2026)
for the separate withdrawal check and index size.

## Rollback

This was the first release on the search host. For a later regression,
restore the six files from the last verified web revision and repeat
the checks above. For a critical issue with this first version, disable
only this host's entry point with a temporary 503 response and verify
that guest POSTs stop. Keep the HTTPS redirect and placeholder denial.
Preserve the main and mobile sites, API, database and Android release.
