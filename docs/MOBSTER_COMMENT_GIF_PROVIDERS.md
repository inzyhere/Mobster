# Comment GIF picker
`GIF` opens the existing comment composer’s contextual search sheet. Pick a GIF to attach it to the current draft; press Send to submit it for existing moderation. The device Gallery and My uploads remain available without a provider. No change to application-wide Search.

## Rollout
- Keep production off until the terms and zero-cost, ad-free commercial configuration are confirmed for both providers. Existing comments continue working without keys after applying the schema. New Android clients can still use local attachments against an older API.
- Use separate server-only environment variables `MOBSTER_KLIPY_GIF_KEY` and `MOBSTER_GIFS_SO_KEY`. Configure KLIPY Ads off and a suitable content rating through the Partner Panel, verify approved attribution artwork and authorization for separate provider tabs before activation, and ensure gifs.so access does not return sponsored items. If either provider returns a sponsored response the picker treats that source as unavailable rather than hiding or serving the ads.
- Apply the additive migration (currently numbered 096 to avoid the other pending search migrations) on staging before the API rollout; verify the final migration order against the canonical branch. Do not run it on production from this PR.
- Provider searches are separate, not federated. Backend calls only the fixed provider APIs with finite timeout; Android renders only the approved HTTPS media hosts without redirects or disk caching. No raw provider bytes, arbitrary user URL, or provider secret is written to comments. Only the source and ID are persisted, so removal at the source results in a GIF-unavailable state. Search sends only the query to the selected provider.
- Keep published provider references readable by leaving that provider’s key configured if temporarily withdrawing the selector in a later app update. Existing moderation/report tools can inspect a GIF before approving or removing the comment; ordinary comment rate limits still apply.

## Staging checks
1. Select each provider, search and paginate, attach without posting, then Send with and without text. Repeat as a reply and simulate a failed send/retry.
2. Review and approve pending GIFs, reload, then report and remove one. Check older clients and existing Gallery/My uploads attachments.
3. Switch providers with requests in flight; verify no mixed results or ads, and check provider outage, invalid CDN URL, no-key behavior and unavailable GIFs.
4. Check provider attribution, TalkBack, light/dark UI and Android device playback before merging or enabling keys.

Provider references: [KLIPY API terms](https://klipy.com/support/api-terms) and [gifs.so REST docs](https://gifs.so/api/docs).
