# Unified persistent playback — source-grounded implementation roadmap

## Product contract

Exactly three logical playback experiences, independent of the entry point:
long-form video, Shorts, and music. All authorized native streams use Media3;
there must be no decoder per feed card/provider. A source's security/lifecycle
requirements remain binding: restricted inline media uses an exclusive,
foreground-only lease of the existing playback engine and never persists
signed transport credentials. Only music supports ordinary background playback.
A session can retain identity, queue and resume state while its decoder is
not active; that is distinct from keeping three hardware decoding pipelines alive.

## Research audit (Gemini blueprint, 26 Dec 2026)

- [Media3 background playback](https://developer.android.com/media/media3/session/background-playback)
  and [player interface](https://developer.android.com/media/media3/session/player):
  use a long-lived session, bind controls to its owner, detach/re-attach surfaces
  rather than reconstructing the decoder. [MediaSessionService guidance](https://developer.android.com/reference/androidx/media3/session/MediaSessionService)
  explicitly warns that multiple advertised sessions can duplicate the app in
  system media controls. Do not create three parallel Android services merely
  because there are three presentation surfaces.
- [Media3 preload manager](https://developer.android.com/media/media3/exoplayer/preloading-media/preloadmanager)
  owns prioritized nearby-media preparation. The report conflates Transformer,
  an editing/export library, with playback cache/preloading. Mobster already
  uses Media3 1.6.1, a DefaultPreloadManager and bounded cache; validate its
  behavior before replacing it. Avoid an untested dependency upgrade.
- [YouTube IFrame API](https://developers.google.com/youtube/iframe_api_reference)
  and [required minimum functionality](https://developers.google.com/youtube/terms/required-minimum-functionality)
  describe the official visible player, but the owner explicitly rejected all
  embedded playback on 26 Dec. Mobster now reports native playback unavailable
  for YouTube page/transport identities unless a separately authorized source
  exists. It never silently embeds or attempts to extract protected music.
  Other native streams must be authorized; public metadata does not grant reuse rights. The report's platform performance targets are goals, not measured
  Mobster results. Current app UX screenshot and gesture parity is unverified.

## Canonical source baseline

| Concern | Existing code | Confirmed gap and direction |
| --- | --- | --- |
| Video/music engine | MobsterPlaybackService, VideoPresentation, MobsterVideoSurface | Single service and native surface handoff already implemented; active video/music share decoder. New explicit video cancels the music queue rather than suspending it. Separate logical session state and keep existing native controller ownership. |
| Queue/resume | MusicTimeline, MobsterMusicCheckpoint, LocalPlaybackProgressStore | Encrypted account-scoped music queue and local progress already exist. Reuse them; no parallel Room store unless there is a demonstrated migration requirement. |
| Shorts | ShortsFeedScreen, ShortsPlaybackCoordinator/Engine, SharedShortsLeasePool | Process-native engine reused across Home/Search routes and short navigation/configuration gaps; foreground leases and route epochs fence callbacks. Route exit immediately clears sources and checkpoints playhead, then an idle-only resource budget releases unused engine. Optional standby remains bounded speculative work. |
| Legacy post audio | MobsterPostAudioPlayer | Formerly allocated an ExoPlayer per card. Route through existing restricted foreground service lease instead; do not expose legacy signed URLs to a durable queue. |
| Restricted media | ForegroundMedia, MobsterPostMedia, MobsterVideoSurface | Already borrows service player and checks ownership; binding failures must release/reset presentation. |
| Arbitration | musicSessionActive, VideoPresentation.active, Android audio focus | The explicit Shorts Play action formerly destroyed the managed music queue. This patch suspends it, retains the queue/playhead, and re-blocks Shorts when music is explicitly resumed. Full cross-domain ownership still requires a central lease. |
| Provider routing | MobsterPlaybackRouter, PlaybackStreamResolver, NativePlaybackAccess | Native Media3 for direct/own/local media; shared native unavailable surface for restricted provider identity, no embed. |
| Gesture/UI | MOBSTER_PLAYER_MOTION.md and current screen components | Actual visual/gesture/device verification still pending. Retain Mobster UI kit, glass navigation, and separate music experience. |

## Phases, ordered by dependency

1. Remove stray per-card playback ownership and fail closed on lost restricted
   surface binding. Restore the native Short's playhead at first activation of
   a recreated session using the existing local progress store, partitioned
   by account and stable media identity; never persist a signed stream URL.
   This is checkpoint continuity, not retention of a decoder across a
   navigation or rotation.
2. Introduce one authoritative active-domain ownership/state contract in the
   existing service/coordinator, with explicit start intent, generation
   invalidation of stale async completions and pause-without-destroy across
   domains. Retain independent video, Shorts and music logical states and
   queue; explicit dismissal clears only the selected session. Test both
   directions of every cross-domain transition and signed-out/account switch.
   Initial slice: explicit Shorts Play yields the managed music session without
   dismissing it; pending audio completion receives the paused intent. The
   next slice adds suspension of the independent managed music timeline and
   checkpoint during native or restricted video handoff. Closing the video
   restores the paused logical music session without restoring any signed
   source. Its source is resolved afresh only on explicit music playback.
   Long-form video retains an independent in-process, account-scoped stable
   queue on a domain switch; explicit reopening of the same video/catalogue or
   exact offline playlist occurrence may recover that queue only when it did
   not supply a new queue. Explicit video close clears it. Live or unknown signed
   transport identities are excluded. The existing local progress store
   preserves playhead independently; no video autoplay or hidden playback.
   Further slice: a process-local foreground Shorts route lease and synchronous
   native audio-revocation guard prevent stale screen callbacks and service
   starts from leaving two active native Shorts decoders. The route-leased
   engine in phase 3 reuses the player while its idle resource budget allows;
   resume checkpoints remain the durable logical session mechanism. Physical
   device and full lifecycle tests are pending.
3. Single application-owned native Shorts engine: a route-scoped lease reuses
   the same primary engine/preloader between foreground Home and Search routes
   or short navigation/configuration gaps. Account generation changes dispose the
   old engine before creating a replacement; stale route completions, quality
   callbacks, and surface updates must present the current lease epoch.
   Leaving a route immediately checkpoints its eligible playhead and drops all
   registered media sources. A 20-second idle-only resource retention budget
   disposes an engine with no live clients; it never delays a UI update or keeps
   a media grant. Native feed identities may be retained only in account-bound
   memory snapshots, never in disk feed snapshots. All restricted content still
   uses the existing foreground lease. Remaining: review entrypoints across
   history, downloads, profile posts and notifications and test on devices.
   One explicit Shorts launch now serves Home, Search, server-classified native
   short cards and history with canonical short URLs or actual owner-scoped
   Shorts watch evidence. User-requested "open full video" stays distinct.
   Unknown legacy/cross-device history without classification, and downloaded
   videos without an authoritative short label, retain their established video
   (or native post) path rather than guessing from length alone.
4. Verify watch/mini/fullscreen gestures, predictive Back, swipe conflicts,
   navigation and lifecycle with the existing native surfaces. Maintain
   independent music queue, artwork and controls; preserve exact colors and
   glass navigation. Provider embed geometry and controls remain compliant.
5. Run native unit, integration and real-device checks: one audible playback
   owner, no independent card decoder, rotation/fullscreen surface handoff,
   account changes and expired grants, process recovery, seek/playhead,
   background music/headset, Shorts pager, low RAM, and actual latency.
   No claim of verified device parity or APK readiness until evidence exists.

## Owner correction: native-only player surfaces (26 Dec)

Remove the YouTube renderer and the social-provider playback dialog from the app playback routes. The common native watch and Shorts surfaces present an accurate unavailable state without a fake play/seek control or a new player. A shared source-access check runs before resolution, including Music prewarming. Existing local and independent native URLs remain supported. Public YouTube discovery/metadata is not native stream authorization; YouTube items unavailable in native mode remain a known coverage limitation rather than an embedded fallback. Preserve audio queue, account scope, navigation, and the existing motion system. Physical interaction and real-device playback remain necessary to verify visual and gesture parity.

## Carousel inline video controls (29 Dec)

Published carousel clips and composer previews already borrow the exclusive
foreground lease of `MobsterPlaybackService`; their default Media3 controller
made the same decoder look and behave like an unrelated player. The attachment
surface now disables the default controller and reuses `MobsterPlayerChrome`,
`MobsterPlayerTopActions`, the common visibility timer and clamped ten-second
seek gestures. Single taps reveal/hide controls; horizontal drags still belong
to the carousel and the seek strip handles explicit scrubbing. Attachment index,
parent-scoped grants and the in-memory playback position stay isolated. There
is no new decoder, fake playlist navigation or full-screen route for a protected
attachment. Speed, mute and available captions remain contextual, and the
music queue and mini-player implementation are unchanged. Local Compose tests
cover play controls, both double-tap directions and horizontal paging; handset
playback/visibility verification is still required.


## Publisher-hosted public-domain video copies (29 Dec 2026)

A YouTube license label alone is not download authorization. An explicitly
selected YouTube video may use a public-domain/CC0 copy that is hosted on
Wikimedia Commons, but only where the exact file metadata declares the required
rights and its structured Credit field links to the exact YouTube video ID.
Conflicting, missing or ambiguous evidence is rejected; no raw YouTube stream,
audio-only extraction, cookies, signature access, or fallback extractor is used.
The canonical Commons file page becomes the native playback identity, and its
publisher CDN exposes a progressive video rendition. The download worker
revalidates the exact file and license before each transfer, insists on matching
video MIME and stable range validators, and rejects redirects or unavailable
ranges for this path. User-supplied direct files and other existing authorized
media paths are unchanged. A bounded optional lookup runs only on an explicit
Watch request and will not replace current playback after navigation. A short
memory cache may use a successfully discovered copy on a later tap. Ordinary
feed/Shorts provider playback is unchanged for unmatched originals. Public-domain
metadata is a publisher declaration, not a guarantee about third-party rights.
The official YouTube API does not provide blanket download authorization.
