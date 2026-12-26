# Mobster web application

First implementation slice: shared guest discovery web client, not a separate platform. No seed cards or fabricated catalogue. The backend remains the authoritative feed, video search and music playback service.

## Host layout

- `mobster.online` is the desktop and tablet entry point. `m.mobster.online` is the phone entry point.
- Both hosts use the **same** `web/public` deployment artifact (no duplicate frontend). Root document requests on the owned hosts are temporarily routed using browser mobile signals; tablet and desktop mode use the main host. Layout also adapts to viewport and safe areas. No API or `/.well-known/` redirects.
- The existing Hostinger site remains live until the new deployment is approved and checked. Create the mobile subdomain on the existing plan only if available at no extra charge; ensure TLS for both. Both document roots must serve the same release and `index.php` rather than the temporary landing page.
- Preserve existing `/.well-known/assetlinks.json`, TLS, domain verification and all existing DNS records. Don't change the passkey relying party or add trust origins without verifying the existing account configuration.
- PHP 8.1+ with cURL on the existing hosting plan. The small, bounded same-origin gateway forwards only an allowlist of public read operations to the verified existing Mobster platform API. It does not issue credentials, bypass CORS/security, relay media bytes, create a database, or provide arbitrary upstream URLs. Signed media is loaded directly from the authorized catalogue delivery URL; external video search opens the original publisher, not an invented direct stream. Gateway traffic shares hosting egress; verify existing upstream rate limits and privacy logging before public rollout. No additional Render service or paid dependency.

## Working source scope

Home and Shorts feed, music catalogue, video-only query search and continuation, guest recent search history (on-device/browser storage only, 30 entries / 90 days, removable/clearable), loading/empty/error states, light/dark/system themes, accessible responsive navigation, native browser video/audio controls for eligible catalogue grants, music playback grant resolution. Search discovery state is rendered truthfully.

Next: verified live end-to-end catalogue and open-web search behavior; unified account/passkey flow (verify RP, both HTTPS origins, same account UUID and safe session transport), signed-in history/library, playlists, player queue, full-screen/shorts interaction, Pulse/profile/posts/comments, account/signup, BYOS/GIF gates. These are not silently represented as functional or enabled. Keep a single upstream backend and use existing product rules. Do not expose API/admin internals in the client. The native app build is unaffected.

## Local verification

```sh
php -S 127.0.0.1:8080 -t web/public
node --test web/tests/core.test.mjs
php web/tests/gateway.test.php
```

Production release requires real API availability, DNS + TLS, both layouts, existing association parity, no browser mixed-content errors and truthful search/feed behavior; no deploy or migration is included in this source-only milestone.

### Initial verification (December 26, 2026)

- PHP 8.4 syntax checks passed for all five PHP files; 18 gateway/host assertions passed.
- JavaScript syntax check and 4 Node unit tests passed.
- Chromium browser fixture smoke passed at desktop 1440×900 and phone 390×844: navigation, continuation with matching session, video-only rendering, back navigation, theme, history and failure states. Fixtures are test-only; live visual and device checks remain.
- Local PHP HTTP gateway returned 200 with 11 actual home feed items and a feed session token; mobile host routing returned 302 to `m.mobster.online`; arbitrary upstream argument returned 400. The live search endpoint returned HTTP 200 for "linux tutorial" with zero results and `discovery=discovering`; this is an unresolved search coverage test, not search completion.
- No DNS, production hosting, APK, database, or provider configuration changes.
