# Mobster web application

Web implementation: shared discovery and signed-in account web client, not a separate platform. No seed cards or fabricated catalogue. The backend remains the authoritative feed, video search and music playback service.

## Host layout

- `mobster.online` is the desktop and tablet entry point. `m.mobster.online` is the phone entry point.
- Both hosts use the **same** `web/public` deployment artifact (no duplicate frontend). Root document requests on the owned hosts are temporarily routed using browser mobile signals; tablet and desktop mode use the main host. Layout also adapts to viewport and safe areas. No API or `/.well-known/` redirects.
- Both domains now share the same existing Hostinger public_html directory. The mobile CNAME points to mobster.online; both HTTPS certificates were verified active. Keep the original landing page and previously deployed asset versions for rollback. Upload the next versioned assets and PHP helpers first and change index.php last; verify live before declaring a release.
- Preserve existing `/.well-known/assetlinks.json`, TLS, domain verification and all existing DNS records. Don't change the passkey relying party or add trust origins without verifying the existing account configuration.
- PHP 8.1+ with cURL on the existing hosting plan. The small, bounded same-origin gateway forwards only an allowlist of public and authenticated operations to the verified existing Mobster platform API. It does not mint credentials, bypass CORS/security, relay media bytes, create a database, or provide arbitrary upstream URLs. The PHP backend-for-frontend holds the existing API tokens in a host-only Secure HttpOnly SameSite=Lax session; browser JS receives only the authenticated account ID. Explicit same-origin checks and account-ID binding protect mutations and stale tabs. Signed media is loaded directly from the authorized catalogue delivery URL; external video search opens the original publisher, not an invented direct stream. Gateway traffic shares hosting egress; verify existing upstream rate limits and privacy logging before public rollout. No additional Render service or paid dependency.

## Working source scope

Home and Shorts feed, music catalogue, video-only query search and continuation, guest recent search history (on-device/browser storage only, 30 entries / 90 days, removable/clearable), loading/empty/error states, light/dark/system themes, accessible responsive navigation, native browser video/audio controls for eligible catalogue grants, music playback grant resolution. Search discovery state is rendered truthfully.

Signed-in web source now uses existing Mobster account password sign-in, rotating refresh, profile read/edit, server search history and video library, public account discovery/follow, text posting, comments/reactions, notifications, music playlists and playback queue. No new signup endpoint is exposed: SMS verification is not ready. Passkey-only web sign-in cannot use the existing Android RP directly: the actual live WebAuthn options resolve to mobster-platform-api-3kk4.onrender.com, not the mobster.online registrable domain. A standards-compliant related-origins or redirect-based auth flow requires an isolated backend change, verification, and separate release; never change the existing RP or create a second account. Existing password sign-in is the real supported method for this web slice. User-account end-to-end sign-in remains owner verification. Next: open-web search coverage, genuine browser passkey, verified SMS signup, profile photo/creator uploads, expanded player/Shorts/Pulse and remaining social/media integrations; no fake controls. Keep a single upstream backend and use existing product rules. Do not expose API/admin internals in the client. The native app build is unaffected.

## Local verification

```sh
php -S 127.0.0.1:8080 -t web/public
node --test web/tests/core.test.mjs
php web/tests/gateway.test.php
php web/tests/account.test.php
python web/tests/browser_smoke.py
```

Production release requires real API availability, DNS + TLS, both layouts, existing association parity, no browser mixed-content errors and truthful search/feed behavior; no deploy or migration is included in this source-only milestone.

### Initial verification (December 26, 2026)

- PHP 8.4 syntax checks passed for all five PHP files; 18 gateway/host assertions passed.
- JavaScript syntax check and 4 Node unit tests passed.
- Chromium browser fixture smoke passed at desktop 1440×900 and phone 390×844: navigation, continuation with matching session, video-only rendering, back navigation, theme, history and failure states. Fixtures are test-only; live visual and device checks remain.
- Local PHP HTTP gateway returned 200 with 11 actual home feed items and a feed session token; mobile host routing returned 302 to `m.mobster.online`; arbitrary upstream argument returned 400. The live search endpoint returned HTTP 200 for "linux tutorial" with zero results and `discovery=discovering`; this is an unresolved search coverage test, not search completion.
- No DNS, production hosting, APK, database, or provider configuration changes.

### Hosted foundation and account iteration

The initial release was published through the existing Hostinger plugin on December 26: desktop/tablet apex and mobile host return HTTP 200 with the actual shell; phone-to-mobile and desktop-to-apex HTTP 302 verified, mobile gateway returned 11 live catalogue items. The pre-existing apex assetlinks endpoint was 404 both before and after (Android passkeys are scoped to a different existing RP). No Android backend identity configuration was changed.

Version 2 uses an immutable asset directory so the previously deployed client can keep functioning during upload; only switch the root entry after source verification and file staging. Server-side tokens are never exposed in localStorage or client JSON. Test-only browser fixtures use synthetic account and post IDs; real credentials and production mutations were not exercised by automated tests.

Account iteration checks: PHP syntax (10 files), 18 gateway/host and 25 auth/route assertions, four JS unit tests, desktop/phone guest Chromium smoke and authenticated fixture workflow passed. PHP HTTP checks verified anonymous session, private endpoint rejection, cross-origin mutation rejection, invalid login payload rejection and stale account-header rejection. These are not production credential or post tests.

### Web passkey capability (staged)

Related Origin Requests now have a gated implementation in the canonical source. Read `docs/MOBSTER_NATIVE_AUTH.md`. Version 3 may be hosted while the backend remains unchanged: the passkey button remains absent until the existing RP serves the exact approved related-origin document. The new backend trust setting is separately gated and does not change Android's RP. Source tests exercise standard cryptographic assertions with the original RP and the explicit web origins; they do not establish real-device authentication.

## Reference-based web redesign

The web UI uses the owner's original 82 light/dark screen references and the provided Material Symbols Outlined paths; native device chrome and preview-only imagery are not copied into production. See [screen coverage ledger](DESIGN_REFERENCE_82.md) for the current explicit status of every reference. Native-only device functions and unavailable backend/provider capabilities are not faked. Both hostnames use the same live data and account backend. Passkey relying party, association, and authentication PHP remain unchanged.
