# Mobster screenshot-driven redesign — retained product requirements

Source: user's five YouTube screenshots supplied in the conversation, plus the explicit request for functional continuing mini video playback and gesture animation. These are design references, not a request to copy YouTube branding.

## Required visual system
- Both dark and light themes; compact branded app bar with notifications and search.
- Flat, horizontally scrollable category tabs with an underline for selection. Keep Mobster's supported categories and routes; no invented provider features.
- Edge-to-edge 16:9 video thumbnails, bottom-right duration, title (two lines), creator avatar/name and actual metadata. Compact reaction/comment/save/overflow actions; only expose functional actions. Bottom-rounded metadata surfaces and clear inter-item spacing.
- Soft blurred ambient light flowing from thumbnail colors into the metadata surface in both dark and light themes. Keep text readable and use a small artwork sample rather than an expensive full-screen blur.
- Compact bottom navigation, consistent icons and typography. Remove nonessential descriptions, repeated labels and fake counts.
- Preserve immersive Shorts, separate audio-focused player, compact Me/library and dismissible Instagram-inspired first-launch authentication (only at first launch).

## Continuing video player
- Use the existing playback service as the single source of truth, same native player and current media position across card, mini and expanded playback.
- Compact live preview at lower right above navigation, pause/play, close, progress line; larger preview on upward drag or tap, compact on downward drag, smooth spring animation. Eventually use an overlay that does not reflow the feed; preserve aspect ratio including vertical video.
- Reopen full player without restarting media; save progress on dismissal, use existing persisted progress and preserve playback identity including catalogue context. Audio remains in the independent music player.
- Horizontal swipe-to-dismiss, interactive transition to full player, stable view ownership, immediate metadata updates and proper lifecycle behavior are required. Respect official provider embed restrictions; no audio extraction or unofficial bypass for protected media.
- Verify Home, Search, full player, Shorts, audio, background/foreground, retry, pause, close, rotation and progress continuation on device. No extra cost, no APK build or GitHub Actions from the assistant.

## First implementation status
Native service mini player: real PlayerView, compact/expanded preview size animation, vertical swipe, play/pause, close, progress, full-player entry, handoff from scrolled-away Home card. Uses existing service checkpoint persistence. This is not the complete redesign: overlay placement, continuous drag-follow animation, horizontal dismissal, official embed continuation, and full-player transition without re-resolution still require implementation and device testing. No claims of visual or runtime verification until an APK is tested.

## Second implementation checkpoint
- Home and Search now host the continuing player in a bottom-end overlay, outside feed/list sizing. Shorts hides the mini surface to avoid overlapping players.
- Native preview follows vertical drag size, animates to compact/expanded width, preserves video orientation, and dismisses on a deliberate horizontal swipe. Android compile and gesture/surface tests remain pending. Full-player service attach and official provider embed continuation remain separate tasks.

## Third implementation checkpoint
- Thumbnail-derived soft color gradients added to Home and search metadata and full-player details. This approximates the supplied blurred ambient-light effect using a small image sample, not live-frame blur. Full-player thumbnail metadata is passed through. Device visual verification and native/official-player handoff remain pending.

## Fourth implementation checkpoint
- Native mini-player full-screen entry requests attachment to the existing service session, matches media URL and validated catalogue identity, and avoids resolving or resubmitting a healthy current stream. Position, pause and mute state are retained on this route. If the active session is unavailable, normal resolution is used. Official YouTube WebView playback is not yet covered; device transition/compile verification pending.

## Fifth implementation checkpoint
- Official YouTube embeds now use a canonical video-ID progress key across Home and full-player views. Resume on reopening, checkpoint by elapsed time (including backward seeks), and save on pause, dismissal and completion. Home releases its inline surface when opening full playback; native video attaches to the current service session. Official embedded playback still reloads the provider player on a view change; this checkpoint does not claim a continuous live YouTube mini-video surface. Device testing remains pending.

## Sixth implementation checkpoint
- Home now uses a compact branded toolbar with independently persistent underlined category tabs, edge-to-edge media, dark neutral metadata panels, ambient artwork gradients, tighter title/creator spacing and horizontal overflow. Navigation uses filled selected icons with neutral foregrounds and retains actual Mobster destinations. No fake subscriptions, podcast tabs, comment controls, upload times or counts were introduced. Further provider-backed actions, other screen styling and device verification remain pending.

## Seventh implementation checkpoint
- Search uses edge-to-edge video results, Home-style title/creator rows and rounded search input; Shorts uses a lower contrast scrim and tighter overlay; music gets artwork-derived ambient light, corrected dark-mode transport icon contrast and reduced redundant labels; native Me groups existing library and community destinations into compact rows. No backend behavior was changed. Visual and compilation checks remain pending.

## Eighth checkpoint
- Audio end-of-track identity is retained in memory so queue advance and repeat can observe completion. Music artwork, artist and saved seek position are preserved; reopening the mini audio player restores the current UI queue/history/shuffle/repeat while the service survives. Local audio/video mini-player reopen routes retain the local URI. Queue advancement while the audio activity is absent still needs a service-owned queue controller; process-death queue persistence and device verification remain pending.

## Ninth checkpoint
- Music queue, track resolution, repeat and next-track handling now belong to the playback service. The audio Activity observes service state and no longer owns a competing auto-advance loop. Pending resolutions are cancelled when playback switches or is dismissed. Existing whole-app background pause policy remains unchanged; in-app navigation can continue music. Queue is in-memory only; compilation and real-device checks pending.

## Tenth checkpoint
- Home and Live can open a persistent, visible official YouTube embed outside feed-card composition. The same WebView stays mounted through compact/expanded size changes; its native controls remain unobstructed and the host enforces a 200 x 200 dp minimum viewport. Resize controls sit outside the embed. It pauses when the Activity is covered and closes on unrelated tabs; cross-Activity continuous playback and smaller YouTube floating previews are not claimed. See https://developers.google.com/youtube/terms/required-minimum-functionality. Compilation/device verification pending.

## Eleventh checkpoint
- Added password account creation using the existing native account endpoint, password confirmation and client-side validation. Existing Firebase users are not offered a second-account signup within the migration flow. Production schema remains at version 19 with four historical missing checksums; live authentication remains blocked until the authorized production migration can be completed through an approved administration path. Build-time account origin remains explicit; no backend or credential changes were made.

## Twelfth checkpoint
- Web tab now offers explicit browser navigation to DuckDuckGo when its native index is unavailable or empty, with retry for configured endpoints. No external listings are copied or falsely attributed. Web-index suggestions are scoped to Web and no longer call the experimental third-party index per keystroke. Corrected Android signup username length to match server validation. Actual Mobster global indexing infrastructure and production schema activation remain blocked; no APK build or runtime verification performed.

## Dedicated Mobster Music reference requirements (four user-supplied Apple Music/Classical screenshots)
- Real native audio UI, not a design mockup: large square artwork, soft artwork-derived light, top minimize and overflow, prominent track/artist, compact scrubber with elapsed/remaining time, large unboxed transport controls, volume slider, shuffle/repeat, full queue and track details. Use Mobster branding and existing playback service. Mini player retains artwork/title/artist and play state. Music search and player downloads must use the actual download worker with audio-only choices and MP3 default, not video format choices. Offline playback uses the existing local audio route. Do not claim lyrics, casting, Dolby Atmos, catalog/album browsing or protected-provider audio extraction unless supported by the actual source and implementation. Native source changes committed; build and device verification pending.

## Dedicated music library checkpoint
- Added a Mobster Music bottom navigation destination and Home Music entry, with music-only search, real downloaded-audio library, play-all/shuffled local queues and downloads access. Downloads now open audio in the native player rather than an external app. Search opens the audio player directly and passes artist/album metadata. Local queue entries keep their content URI and playback key during next/previous/repeat. No fabricated recommendations or catalog. Visual/device verification pending.

## Personalized Music feed checkpoint
- Music navigation now has a For you feed backed by the shared /v1/feed music surface, account/guest sessions, feedback and service-side playback grants. Migration 031 and API documentation added. Production migration blocker remains; no database execution, build or device verification performed.
