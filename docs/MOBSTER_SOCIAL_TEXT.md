# Mobster social text: research and implementation plan (2026-12-29)

## What the platforms actually expose
- [Facebook's hashtag introduction](https://about.fb.com/news/2013/06/public-conversations-on-facebook/)
  links tags to topic conversations while retaining the original audience.
- [Meta's Instagram Reels update](https://about.fb.com/news/2023/04/instagram-reels-trending-audio-and-gifts-updates/)
  describes discovery via trending topics and hashtags. [Meta's safety update](https://about.fb.com/news/2024/06/protecting-athletes-and-fans-on-our-apps-during-major-sporting-events-this-summer/)
  documents caption/comment/Story mention controls (everyone, following, no one) and blocking.
- [Meta's Instagram Story link announcement](https://about.fb.com/ja/news/2021/10/linkaccessstickers/)
  describes an explicit link sticker and tap-to-open destination. Instagram help pages were not independently accessible;
  no claim is made about experiments with clickable feed-caption URLs.
- [YouTube hashtags](https://support.google.com/youtube/answer/6390658),
  [mentions](https://support.google.com/youtube/answer/9637404) and
  [external links](https://support.google.com/youtube/answer/13748639) document topic results,
  author autocomplete, creator navigation, notifications, and surface-specific abuse protections.
  YouTube intentionally does not activate arbitrary outgoing URLs in Shorts comments/descriptions.
- These are documented public behaviors, not a reconstruction of their proprietary ranking algorithms.

## Mobster decisions
1. Treat text as plain text, parse #topic, @claimed_username and explicit HTTP(S)/www links.
   Never interpret HTML, email addresses, embedded URL fragments or unsupported schemes as entities.
   Preserve text offsets, copy/select behavior, Unicode, existing design tokens and players.
2. Hashtag results use the authenticated native catalogue/community gates, exact normalized terms,
   paginated chronological keysets, deduplicated carousel parents, and an indexed tag expression.
   Never make private-account posts discoverable to outsiders. No indexing of DMs, stories or comments;
   tapping a tag in those surfaces may open the public native topic view. No artificial global popularity counts.
3. Reuse the existing active claimed-username search and persistent public-profile route. Debounced
   cursor-aware suggestions from the directory, exact resolution on tap, no arbitrary account enumeration
   or legacy handles. Claimed usernames are immutable under the existing account contract.
4. Existing notification triggers and inbox/outbox remain authoritative. Harden mention parsing against
   email/URL false positives, preserve reply-vs-mention deduplication and publication/approval checks.
   A recipient must be able to see the content; block checks remain in force. No new plaintext DM events.
5. Open verified internal links in existing native routes where possible; user-initiated external
   links get an explicit hostname confirmation and Android browser handoff. Never prefetch or resolve
   arbitrary URL previews on the backend (SSRF/privacy/tracking). No intent/file/javascript/deep-link
   execution from user text. Retain source access/moderation and session boundaries.
6. Reuse shared text rendering in posts, comments/replies, profile bio, native video descriptions,
   Stories/live chat and decrypted DMs where available. Do not change the mini music player or layouts.
   Composer suggestions belong next to the existing field, not in duplicate destinations.
7. Add parser tests in Kotlin and database regressions for exact tags, multilingual text, blocked/private/
   withdrawn content, pagination, real mention notifications and non-target false positives. Verify
   migration chain, Android compilation/test/lint, review source. Keep production migration/deploy/APK
   separate from source verification, especially with the current Neon free quota.

### Scope and operational notes
- Native post/caption, comment/reply and standalone upload mentions use the existing
  notification system. External discussions use their already-resolved opaque Mobster
  target; a comment notification opens the authorized discussion directly, never
  a third-party media extraction path. Removed mentions and current mention controls
  are checked at notification read/delivery time.
- Stories and live chat receive local tagged text rendering; the existing story
  mention/reply DM action remains explicit, and ephemeral live chat does not create
  persistent mention notifications. Live external links are displayed as text.
  Encrypted DM bodies are parsed locally only; tapping a handle explicitly resolves
  the account, but typing in a DM does not transmit draft text.
- Authenticated global search treats an explicit #tag or @handle as native intent;
  ordinary video searches and wrapper behavior are unchanged. Suggestions are
  debounced, account-scoped and capped; tag suggestions use a recent eligible sample,
  not a fabricated global trend metric.
- Migration 121 installs the Unicode tag expression index and mention policy. The
  API uses a backward-compatible optional `tag` or `tagPrefix` on
  `GET /v1/community/posts`, and `GET/POST /v1/me/mention-policy`.
  Deploy schema first; do not publish an APK relying on those routes until the
  production backend is verified. No third-party link previews, external indexing,
  background fetches or paid resources required.
