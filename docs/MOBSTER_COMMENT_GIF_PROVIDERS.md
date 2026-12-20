# Comment GIF picker

`GIF` opens one contextual search grid, with Recently used shown when there is no query. Tapping a provider GIF submits a GIF-only comment or reply through the existing moderation path. Any typed text or local attachment stays in the composer. Failed submissions use the same comment ID when the same GIF is tapped again. The device Gallery and My uploads remain available. App-wide Search is unchanged.

The API keeps no GIF copies and no separate history table. Comments store only a provider ID and GIF ID, then resolve media for display. Recents is deduplicated from the authenticated account's last 80 non-removed GIF comments for the active source, returning up to 12 IDs. Apart from in-memory rendering state, media is not downloaded to app storage or copied to Mobster object storage.

## Rollout
- Set server-only `MOBSTER_KLIPY_GIF_KEY` or `MOBSTER_GIFS_SO_KEY` only after verifying zero-cost ad-free production access, content controls, and approved attribution. No keys means no online provider.
- Both adapters are supported. `MOBSTER_COMMENT_GIF_PROVIDER=klipy` or `gifs_so` selects the active source for Search and Recents; when unset, the first configured source in that order is used. One search grid never mixes source results, and an outage does not trigger a query replay at the other provider. Older comments still resolve from their original source if its key is still configured.
- Disable ads for the KLIPY app key and ensure gifs.so access does not return sponsored items. Sponsored responses are treated as unavailable. Keep only the attribution required on GIF content; no provider selector or provider tabs. Verify approved branded assets before a production launch.
- Apply the additive migration (currently numbered 096 after parallel search migrations) in staging, before deploying this API. Do not run it on production from this draft.
- Backend traffic is restricted to fixed upstream API hosts. Android draws from allowed HTTPS media hosts, without redirects or persistent caching. Only the search text is sent to the active provider.

## Staging checks
1. Open GIF and verify Recents is empty for a new account. Search and tap a GIF to post directly. Repeat as a reply, with text already typed, and after a timed-out response. Text should remain a draft and matching retries should create only one comment.
2. Verify it appears in Recents, another member's Recents does not show it, and repeated use deduplicates. Approve, report, and remove it; verify it disappears when there is no other qualifying use of that item.
3. Repeat with each active source, check no mixture, and verify old comments continue rendering if the old key is still configured. Test no key/no results/outage. Check Gallery and My uploads on old and new clients.
4. Check provider attribution, TalkBack, light/dark UI and Android device playback before merging or enabling keys.

Provider references: [KLIPY API terms](https://klipy.com/support/api-terms) and [gifs.so REST docs](https://gifs.so/api/docs).
