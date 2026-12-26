# Web redesign coverage: original 82 reference states

Source: the owner-supplied 83-page Mobster-Theme-Consistency PDF and matching 82 SVG archive (original screen names and native continuity metadata). Both theme variants reviewed. Material Symbols outlines extracted from those SVGs under the included Apache license. Sample preview photos and invented users/titles are not shipped. This file is a coverage ledger, not a claim of complete parity.

Implemented = corresponding web UI wired to real service/browser behavior, exercised with fixtures where possible; signed-in production operations still need device verification. Partial = a functioning subset. Pending/gated/native-only/superseded are not complete.

| Reference | Title | Status | Actual web behavior |
|---|---|---|---|
| 01-home | Home | implemented | Home feed: real topic catalogue, real mixed feed and persistent nav |
| 02-discover | Discover | partial | Discover viewport with vertical snap; native video swipe lifecycle still differs |
| 03-search | Search | implemented | Focused search, live/local recent queries |
| 04-search-results | Search results | implemented | Video-only real results with compact rows |
| 05-videos-playlists | Videos & playlists | partial | Video results; search backend does not return playlist entities |
| 06-search-shorts | Search Shorts | gated | Backend search supports video only, no Shorts facet |
| 07-search-live | Search Live | gated | Backend search supports video only, no Live facet |
| 08-search-people | Search people | implemented | People facet uses signed-in account search |
| 09-live-rooms | Live rooms | gated | Native live service currently gated; web live room client unavailable |
| 10-live-room | Live room | gated | Live service and chat client unavailable |
| 11-movies-catalogue | Movies catalogue | pending | Movie catalogue not yet integrated with web |
| 12-catalogue-title | Catalogue title | pending | Movie title detail not yet integrated |
| 13-video-player | Video player | partial | Single video element, real playback and action rows; no adaptive quality selection |
| 14-persistent-mini-player | Persistent mini-player | implemented | Collapsible glass player on same DOM/media session |
| 15-fullscreen-playback | Fullscreen playback | implemented | Browser fullscreen where supported |
| 16-video-quality | Video quality | pending | No adaptive quality resolver in web BFF |
| 17-subtitle-track | Subtitle track | implemented | Actual browser text tracks; off and available tracks |
| 18-playback-speed | Playback speed | implemented | Playback speed controls on real media |
| 19-download-options | Download options | pending | Download grant integration and rights/quality picker |
| 20-player-options | Player options | implemented | Player option sheet with supported actions |
| 21-music | Music | implemented | Real music catalogue and discovery tabs |
| 22-music-library | Music library | implemented | Account music library from existing API |
| 23-music-playlists | Music playlists | implemented | Existing shared account playlists |
| 24-music-search | Music search | implemented | Music search via existing catalogue |
| 25-music-creators | Music creators | pending | Music creator catalogue not yet connected |
| 26-offline-music | Offline music | native-only | Android offline music; web offline storage needs separate design and rights integration |
| 27-music-player | Music player | implemented | Real album artwork, seek and playback, queue controls |
| 28-music-queue | Music queue | implemented | Queue sheet uses actual active queue |
| 29-track-details | Track details | implemented | Current track details |
| 30-create | Create | implemented | Create sheet with actual post route; unsupported actions explicitly gated |
| 31-upload-video | Upload video | pending | Video upload requires supported rights-gated multipart flow |
| 32-upload-photo | Upload photo | pending | Photo upload requires multipart flow |
| 33-upload-audio | Upload audio | pending | Audio upload requires multipart flow |
| 34-write-a-post | Write a post | partial | Text post via original account; media attachments unavailable |
| 35-live-studio | Live studio | gated | Native live service and web studio client unavailable |
| 36-my-uploads | My uploads | implemented | Owner-scoped upload list |
| 37-connect-storage | Connect storage | gated | BYOS service provider authorization pending |
| 38-connect-terabox | Connect TeraBox | gated | TeraBox authorization pending |
| 39-connect-backblaze | Connect Backblaze | gated | Backblaze production storage configuration pending |
| 40-me-profile | Me profile | partial | Real profile and counts; grid of owner media still pending |
| 41-me-library-hub | Me library hub | implemented | Real library/account destinations |
| 42-edit-profile | Edit profile | partial | Display name/bio save; avatar crop/upload not integrated yet |
| 43-public-profile | Public profile | partial | Real profile/follow/relationships; posts/media detail pending |
| 44-find-people | Find people | implemented | Authenticated account search |
| 45-followers | Followers | implemented | Real follower list |
| 46-following | Following | implemented | Real following list |
| 47-blocked-accounts | Blocked accounts | implemented | Private blocked list and unblock |
| 48-hidden-creators | Hidden creators | implemented | Private hidden creator list and restore |
| 49-subscriptions | Subscriptions | implemented | Private subscriptions list |
| 50-community-posts | Community posts | implemented | Community and own posts from backend |
| 51-shared-post | Shared post | pending | Dedicated share route not wired |
| 52-comments | Comments | implemented | Real comment sheet, composer, load pagination |
| 53-notifications | Notifications | implemented | Backend notifications, mark read/dismiss |
| 54-moderation-queue | Moderation queue | pending | Role-gated moderation client; do not expose reviewer functions publicly |
| 55-history | History | implemented | Synced watch and recent search history |
| 56-watch-later | Watch later | implemented | Server-saved video list |
| 57-liked-videos | Liked videos | implemented | Server-liked list |
| 58-disliked-videos | Disliked videos | implemented | Server-disliked list |
| 59-saved-playlists | Saved playlists | partial | Music playlist API only; saved video playlists not yet wired |
| 60-saved-music | Saved music | implemented | Saved music API |
| 61-playlist-detail | Playlist detail | implemented | Actual music playlist track detail; video playlist not available |
| 62-downloads | Downloads | pending | Web download manager; browser cannot inspect Android filesystem/download history |
| 63-add-torrent | Add torrent | native-only | Native torrent client; not reproducible in standard browser without new transport |
| 64-link-extractor | Link extractor | pending | Link extractor needs supported backend endpoint |
| 65-playlist-download | Playlist download | pending | Authorized multi-file playlist download flow not connected |
| 66-mobster-browser | Mobster browser | native-only | Browser is already the web host; cannot embed arbitrary sites securely |
| 67-browser-history | Browser history | native-only | Browser cannot read general browsing history |
| 68-browser-bookmarks | Browser bookmarks | native-only | Browser cannot read system bookmarks |
| 69-schedule-download | Schedule download | native-only | Android background scheduling has no equivalent reliable browser lifecycle |
| 70-settings | Settings | partial | Appearance and About; native-only settings not simulated |
| 71-theme-selection | Theme selection | implemented | System/light/dark theme preference |
| 72-about-mobster | About Mobster | implemented | About and source/licensing links |
| 73-sign-in | Sign in | implemented | Native-style sign-in choices with working shared passkeys preserved |
| 74-create-account | Create account | gated | Verified mobile signup requires approved SMS delivery |
| 75-password-sign-in | Password sign-in | implemented | Existing password sign-in |
| 76-account-security | Account security | partial | Security screen; credential management stays in Android |
| 77-confirm-identity | Confirm identity | gated | Web sensitive-operation reauthentication not connected; backend auth unchanged |
| 78-music-offline-options | Music offline options | pending | Rights-aware music offline grant and policy not connected |
| 79-search-filters | Search filters | superseded | Prior provider toggles superseded by user requirement for unrestricted video-only discovery |
| 80-add-comment-media | Add comment media | gated | Media/GIF comments need authorized asset/provider integrations |
| 81-video-rights | Video · rights not yet confirmed | pending | Upload flow must require rights confirmation before publish |
| 82-post-keyboard | Post · keyboard open | partial | Text composer uses native browser keyboard; attachment draft pending |
