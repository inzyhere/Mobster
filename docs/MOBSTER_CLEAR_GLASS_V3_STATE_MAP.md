# Clear Glass V3 — native Android verification map

Source references: owner-approved Mobster Clear Glass V3, 82 state pairs / 164 light and dark SVGs. These reference screens are design records, not runtime screenshots. The branch contains native Compose source changes, not a reproduced static gallery. Use actual backend/media/account content and permission gates.

## State-by-state verification checklist

Each row identifies the reference, runtime source and visual verification target. Source review is separate from Android compilation and real-device visual/interaction verification; all handset checks here remain pending until the single authorized combined build. Do not mark a state complete merely because it appears in this list.

| # | Reference state | Existing runtime source | Target visual treatment | Device check |
|---:|---|---|---|---|
| 01 | Home | MainActivity · HomeDashboard | Thumbnail color fades behind metadata and actions. The only Search launcher is here. | Pending |
| 02 | Discover | ShortsFeedScreen | Immersive media scrim | Pending |
| 03 | Search | DiscoverySearchActivity | Solid search field and calm, readable result surface. | Pending |
| 04 | Search results | DiscoverySearchActivity | Solid search field and calm, readable result surface. | Pending |
| 05 | Videos & playlists | DiscoverySearchActivity | Solid search field and calm, readable result surface. | Pending |
| 06 | Search Shorts | DiscoverySearchActivity | Solid search field and calm, readable result surface. | Pending |
| 07 | Search Live | DiscoverySearchActivity | Solid search field and calm, readable result surface. | Pending |
| 08 | Search people | DiscoverySearchActivity | Solid search field and calm, readable result surface. | Pending |
| 09 | Live rooms | DiscoverySearchActivity · live rooms | Quiet theme surface; no tint where media is not the focus. | Pending |
| 10 | Live room | MobsterCommunityLiveRooms | Content-edge tint | Pending |
| 11 | Movies catalogue | StremioCatalogueScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 12 | Catalogue title | StremioCatalogueScreen · title detail | Content-edge tint | Pending |
| 13 | Video player | NativeWatchScreen | Content-edge tint | Pending |
| 14 | Persistent mini-player | MainActivity · MobsterPlaybackMiniPlayer | Content-edge tint, Translucent navigation fill | Pending |
| 15 | Fullscreen playback | NativeWatchScreen · fullscreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 16 | Video quality | NativeWatchScreen · Video quality | Content-edge tint, Translucent sheet fill | Pending |
| 17 | Subtitle track | NativeWatchScreen · Subtitle track | Content-edge tint, Translucent sheet fill | Pending |
| 18 | Playback speed | NativeWatchScreen · Playback speed | Content-edge tint, Translucent sheet fill | Pending |
| 19 | Download options | NativeWatchScreen · DownloadOptionsSheet | Content-edge tint, Translucent sheet fill | Pending |
| 20 | Player options | NativeWatchScreen · Player options | Content-edge tint, Translucent sheet fill | Pending |
| 21 | Music | MobsterMusicLibrary | Artwork fade, Translucent navigation fill | Pending |
| 22 | Music library | MobsterMusicLibrary | Translucent navigation fill | Pending |
| 23 | Music playlists | MobsterMusicLibrary | Translucent navigation fill | Pending |
| 24 | Music search | MobsterMusicLibrary | Solid search field and calm, readable result surface. | Pending |
| 25 | Music creators | MobsterMusicLibrary | Quiet theme surface; no tint where media is not the focus. | Pending |
| 26 | Offline music | MobsterMusicLibrary | Quiet theme surface; no tint where media is not the focus. | Pending |
| 27 | Music player | MusicNowPlayingScreen | Artwork fade | Pending |
| 28 | Music queue | MusicNowPlayingScreen · Playing next | Artwork fade, Translucent sheet fill | Pending |
| 29 | Track details | MusicNowPlayingScreen · details | Artwork fade, Translucent sheet fill | Pending |
| 30 | Create | MobsterCreateSheet | Content-edge tint, Translucent sheet fill, Translucent navigation fill | Pending |
| 31 | Upload video | MobsterNativeUploadsScreen · create mode | Content-edge tint | Pending |
| 32 | Upload photo | MobsterNativeUploadsScreen · create mode | Content-edge tint | Pending |
| 33 | Upload audio | MobsterNativeUploadsScreen · create mode | Quiet theme surface; no tint where media is not the focus. | Pending |
| 34 | Write a post | MobsterNativeCommunityScreen · composer | Artwork fade | Pending |
| 35 | Live studio | MobsterCreateScreen · MobsterLiveStudio | Content-edge tint | Pending |
| 36 | My uploads | MobsterNativeUploadsScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 37 | Connect storage | MobsterConnectStorageScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 38 | Connect TeraBox | MobsterConnectStorageScreen · provider | Quiet theme surface; no tint where media is not the focus. | Pending |
| 39 | Connect Backblaze | MobsterConnectStorageScreen · provider | Quiet theme surface; no tint where media is not the focus. | Pending |
| 40 | Me profile | MeScreen · MobsterOwnProfileScreen | Translucent navigation fill | Pending |
| 41 | Me library hub | MobsterNativeMeScreen | Translucent navigation fill | Pending |
| 42 | Edit profile | MeScreen · profile editor | Quiet theme surface; no tint where media is not the focus. | Pending |
| 43 | Public profile | MobsterNativeRelationshipsScreen · MobsterNativePublicProfile | Quiet theme surface; no tint where media is not the focus. | Pending |
| 44 | Find people | MobsterNativeAccountSearch | Quiet theme surface; no tint where media is not the focus. | Pending |
| 45 | Followers | MobsterNativeRelationshipsScreen / native preferences | Quiet theme surface; no tint where media is not the focus. | Pending |
| 46 | Following | MobsterNativeRelationshipsScreen / native preferences | Quiet theme surface; no tint where media is not the focus. | Pending |
| 47 | Blocked accounts | MobsterNativeRelationshipsScreen / native preferences | Quiet theme surface; no tint where media is not the focus. | Pending |
| 48 | Hidden creators | MobsterNativeRelationshipsScreen / native preferences | Quiet theme surface; no tint where media is not the focus. | Pending |
| 49 | Subscriptions | MobsterNativeRelationshipsScreen / native preferences | Quiet theme surface; no tint where media is not the focus. | Pending |
| 50 | Community posts | MobsterNativeCommunityScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 51 | Shared post | SharedPostActivity | Quiet theme surface; no tint where media is not the focus. | Pending |
| 52 | Comments | MobsterNativeCommentScreen · proposed sheet over player | Content-edge tint, Translucent sheet fill | Pending |
| 53 | Notifications | MobsterNativeNotificationScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 54 | Moderation queue | MobsterNativeReportQueue · role gated | Quiet theme surface; no tint where media is not the focus. | Pending |
| 55 | History | WatchHistoryScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 56 | Watch later | MobsterNativeLibraryScreen · saved | Quiet theme surface; no tint where media is not the focus. | Pending |
| 57 | Liked videos | MobsterNativeLibraryScreen · liked | Quiet theme surface; no tint where media is not the focus. | Pending |
| 58 | Disliked videos | MobsterNativeLibraryScreen · disliked | Quiet theme surface; no tint where media is not the focus. | Pending |
| 59 | Saved playlists | MobsterSavedPlaylists | Quiet theme surface; no tint where media is not the focus. | Pending |
| 60 | Saved music | MobsterSavedMusic | Quiet theme surface; no tint where media is not the focus. | Pending |
| 61 | Playlist detail | MobsterSavedPlaylists · items | Quiet theme surface; no tint where media is not the focus. | Pending |
| 62 | Downloads | VidzapScreens · DownloadsScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 63 | Add torrent | VidzapScreens · proposed sheet over Downloads | Translucent sheet fill | Pending |
| 64 | Link extractor | SearchBrowserActivities · SearchActivity | Quiet theme surface; no tint where media is not the focus. | Pending |
| 65 | Playlist download | SearchBrowserActivities · playlist selection | Quiet theme surface; no tint where media is not the focus. | Pending |
| 66 | Mobster browser | BrowserActivity | Quiet theme surface; no tint where media is not the focus. | Pending |
| 67 | Browser history | BrowserActivity · History overlay | Translucent sheet fill | Pending |
| 68 | Browser bookmarks | BrowserActivity · Bookmarks overlay | Translucent sheet fill | Pending |
| 69 | Schedule download | DownloadScheduleSelector · download schedule overlay | Translucent sheet fill | Pending |
| 70 | Settings | VidzapScreens · SettingsScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 71 | Theme selection | VidzapScreens · Appearance filter chips | Quiet theme surface; no tint where media is not the focus. | Pending |
| 72 | About Mobster | VidzapScreens · AboutScreen | Quiet theme surface; no tint where media is not the focus. | Pending |
| 73 | Sign in | MobsterAuthenticationActivity | Quiet theme surface; no tint where media is not the focus. | Pending |
| 74 | Create account | MobsterAuthenticationActivity · registration | Quiet theme surface; no tint where media is not the focus. | Pending |
| 75 | Password sign-in | MobsterAuthenticationActivity · password | Quiet theme surface; no tint where media is not the focus. | Pending |
| 76 | Account security | MobsterAuthenticationActivity · account management | Quiet theme surface; no tint where media is not the focus. | Pending |
| 77 | Confirm identity | MobsterAuthenticationActivity · confirmation | Quiet theme surface; no tint where media is not the focus. | Pending |
| 78 | Music offline options | MobsterMusicOfflinePolicyDialog | Artwork fade, Translucent sheet fill | Pending |
| 79 | Search filters | DiscoverySearchActivity · provider filter overlay | Translucent sheet fill | Pending |
| 80 | Add comment media | MobsterNativeCommentScreen · attachment picker | Content-edge tint, Translucent sheet fill | Pending |
| 81 | Video · rights not yet confirmed | MobsterNativeUploadsScreen · rights-gated selected state | Content-edge tint | Pending |
| 82 | Post · keyboard open | MobsterNativeCommunityScreen · keyboard design state | Artwork fade | Pending |

## Scope and validation gates

- Build only after the pending source is consolidated; no individual GitHub workflow or APK for each patch.
- Verify native layouts at handset size in both modes: font scaling, 48dp targets, nav insets, keyboard, reduced motion, scroll tail clearance, loading/empty/error/offline, role and provider gating.
- Test real media, queue, playback and navigation; do not use reference artwork or fake posts/results to fill empty states.
- Native backdrop blur is not claimed by a static mockup; the current low-cost clear capsule and localized contrast backing are real alpha compositing with opaque control foregrounds. Actual moving-media readability and performance require device verification.
- Maintain one shared Search launch route and no duplicate detail navigation bars. Preserve actual account identity, service ownership, download permissions, session isolation, and safety contracts.


## Source review evidence and deliberate differences

- All 82 reference states were mapped and their light/dark designs reviewed across the native Explore, playback/music, creation/storage, social/library and utility/account groups. The integrated source revision uses real dynamic content and shared components; the reference photographs and identifiers are not app assets.
- State 08 now uses the actual signed-in Mobster username directory within the existing Search activity, with its real public-profile flow. Account queries are isolated from video search history, provider requests, and video ranking.
- State 14 preserves the existing single native draggable video surface and its playback ownership instead of converting it to the reference’s exact horizontal video strip; compact Music uses the shared glass background and preserves its gestures and controls.
- State 35 offers the actual authorized live-room scheduling/camera preview flow; starting an encoder-backed live session remains permission and provider gated.
- States 37–39 retain the secure TeraBox/Backblaze account and upload gates. No fake connected storage, unlimited quota, or provider approval is implied.
- Legacy text/audio profile content retains the appropriate playable layout; no fabricated public profile counts or saved playlist quantities. Existing backend-provided availability is used.
- State 69 preserves the existing global Wi-Fi policy and actual immediate/1h/6h/custom scheduling. State 74 does not imply the user can select a passkey-signup name before the existing server automatically generates a temporary username.
- Root clear shell is 36% and 42% opaque, with localized opaque-foreground contrast backing; calculated worst-case standard sRGB text contrast is 7.24:1 light and 5.40:1 dark. Selected red icon contrast is 3.70:1 and 3.49:1. These are source color calculations, not a moving-media device test.
- Actual video frame backdrop blur is deliberately not claimed. No new blur dependency was added to the existing Compose toolchain without compilation evidence; the implemented alpha-based fallback keeps overlay content sharp. Runtime blur and exact horizontal video mini geometry remain visual validation work.
- Static syntax parser diagnostics did not increase relative to the prior combined source after normalizing catch/finally line breaks for the parser; this is not equivalent to a Kotlin/Android compile. Source checks preserve navigation destinations, People account boundaries, post actions, queue, download and owner/security gates.
- No new workflows, APK artifacts, production changes or migrations performed for the redesign.
