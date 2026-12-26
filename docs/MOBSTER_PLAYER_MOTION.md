# Native mobile video and Shorts interaction contract

This supersedes earlier regular-video and Shorts interaction decisions wherever they conflict. It does not change Music playback, queue, mini-player, or routing.

## Reference behavior and Mobster adaptation

- [YouTube Miniplayer](https://support.google.com/youtube/answer/9162927?co=GENIE.Platform%3DAndroid&hl=en): tap Back or swipe down to minimize while browsing; tap the compact video to return; play/pause and close controls; Shorts are excluded. Current YouTube also documents draggable/resizable and hidden edge states. Mobster keeps the same video surface in a floating, bounded mini-player. Drag the video to move it, tap to reopen, double-tap to choose a larger or smaller size, and use overlaid play/pause or close. Edge hide and continuous mini-player pinch resizing are not implemented by this change.
- [Fullscreen](https://support.google.com/youtube/answer/72689?co=GENIE.Platform%3DAndroid&hl=en): explicit fullscreen affordance, landscape viewing, pinch to fill, explicit exit. Back leaves fullscreen before minimizing. Mobster uses sensor landscape (both horizontal orientations) and restores the captured host orientation and window bars/insets on exit. Fullscreen pinch chooses fit/fill rather than continuous magnification. Automatic sensor-driven rotation and portrait fullscreen gesture parity are not asserted.
- [Speed and seeking](https://support.google.com/youtube/answer/7509567?co=GENIE.Platform%3DAndroid&hl=en): tap the video to reveal settings, double-tap a side to seek by ten seconds, hold while playing for temporary 2×, release/cancel to restore the previous speed. Retain existing scrubber and playback speed sheet.
- [Quality](https://support.google.com/youtube/answer/91449?co=GENIE.Platform%3DAndroid&hl=en) and [timeline navigation](https://support.google.com/youtube/answer/12825599?co=GENIE.Platform%3DAndroid&hl=en): offer available stream quality, retain seek preview/commit and available caption tracks. Mobster does not invent timeline preview thumbnails, chapters, or unsupported resolutions.
- [Shorts](https://support.google.com/youtube/answer/12319243?co=GENIE.Platform%3DAndroid&hl=en) and [TeamYouTube Shorts player updates](https://support.google.com/youtube/thread/445002770?hl=en): dedicated vertical feed, tap immediately to pause/resume, hold an edge for temporary 2× if active, use explicit reaction buttons. Removed the delayed double-tap-to-like gesture. The edge-hold behavior is documented as a rollout; account/device differences are possible. Keep existing feed and engagement actions independent from regular video and Music.

## Navigation ownership

Explicit long-form thumbnails in Home and Search now enter the watch page; eligible Shorts enter the existing dedicated feed with a bounded local item window. Ordinary tabs keep the active video host intact. Shorts, Music, and creator surfaces retain separate ownership and stop regular video when appropriate. An in-app Activity handoff retains video only when the original host owner and session-generation-checked handoff match; the destination still checks the live service identity before attachment. Search query changes leave the watch session alone. Device navigation and Activity lifecycle continuity require actual verification.

## Engineering constraints

MobsterPlaybackService remains the owner of regular video. NativeWatchScreen keeps one PlayerView mounted while moving between watch, compact and fullscreen. ShortsPlaybackCoordinator owns the active Short. No provider permissions, extraction, account ownership, source guards, Music playback, or protected live playback policy changes. Temporary speed operations are restored on release or cancellation.

## Verification to perform on Android

Home/search video tap → watch, controls reveal, pause/resume, left/right double-tap, long hold with a non-default speed and release, cancel hold by moving or navigating, quality/captions, scrub/release, enter/exit fullscreen and restore orientation, pinch fit/fill, Back again → mini-player, browse → drag to move, double-tap to resize, tap to expand, close. For Shorts: tap, vertical swipe both directions, edge hold/release/cancel, check page ownership after swipe, explicit like, comments and share, and no regular-player miniplayer. Repeat with buffering and seekable/non-seekable media. Confirm Music queue and mini-player are unchanged.

Source inspection and documentation alone are not device execution evidence. Do not mark these scenarios passed absent a corresponding Android run.

## YouTube playback correction (26 December 2026)

YouTube page identities use the **visible official IFrame player within Mobster**,
not direct-stream extraction, native decoder fallback, or a scraped stream URL.
The actual app ID supplies the documented referring origin. The provider owns
the controls, ads, playability and captions; Mobster controls navigation outside
the viewport. Compact or background states release the player (no audio-only
mini or background playback). Shorts use the same player only for the settled
visible page, with actions outside the viewport; Media3 remains authoritative
for other authorized media and Music remains separate. Non-embeddable content
has an explicit original-YouTube action rather than another extraction attempt.
An embedded-player route is not an authorization to download YouTube media.

Public thumbnail candidates are shared across regular feed, watch, search,
history and Shorts; native-account assets retain their authorized poster route.
See official requirements: https://developers.google.com/youtube/terms/required-minimum-functionality
and API: https://developers.google.com/youtube/iframe_api_reference.
Actual provider playability and device/Compose verification require the signed APK.

## 26 December follow-up: watch interaction and reply implementation

Owner's phone exposed an orientation leak (landscape after pressing exit-fullscreen,
then landscape Home with compact player). The old composable captured a mutable
requested orientation and only restored it on fullscreen effect disposal. Now the
stable watch host owns a transition policy: ordinary and compact = requested portrait,
fullscreen = requested sensor landscape; icon, Back and vertical video gestures share
one transition. Exit fullscreen leaves the watch expanded and does not close or
resubmit native playback; only a later minimize action collapses. Queue changes do
not capture landscape as the return baseline. Window insets are restored from the
pre-fullscreen snapshot. On large screens Android may ignore orientation requests.

Native authorized video: swipe up on the video enters fullscreen, swipe down
in fullscreen exits to expanded portrait, swipe down from portrait minimizes.
Video-only gesture arbitration separates seeking/buttons from navigation, multi-touch
cancels a vertical drag, pinch adjusts the media surface continuously within 1–3×,
and repeated seeks display directional feedback. Press-and-hold returns the previous
playback rate on release; new video selection resets a temporary speed carry-over.
The seek track commits once on release, previews the selected time, allows finer
movement by lifting upward and switches remaining/total time on tap. No fabricated
seek thumbnails/chapters. Native floating mini-player: drag, tap to expand, double-tap
size, pause/play, close, or intentional fast-edge swipe to hide and pause; tap the
edge handle to resume only if it was previously playing. No hidden audio playback.
The provider-owned visible YouTube embed retains its controls, branding, ads and
size constraints; compact states retain a poster rather than unauthorized playback.

Watch layout: media first, title and real description summary, creator row,
horizontal action chips, explicit Comments entry, then full-width recommendation
posters and readable metadata. Removed redundant per-recommendation comment buttons.
Fullscreen controls are contextual and the navigation arrow hides with them.
Shorts: native tap/edge-hold/lock, reset on source switch, pause mute action and clear
screen mode; YouTube iframe keeps its non-overlaid social actions. Shorts navigation uses the vertical pager, not fixed Previous/Next text buttons.
Music navigation, player and gestures are not redesigned.

Reference research (official): https://support.google.com/youtube/answer/72689 ,
https://blog.youtube/news-and-events/tips-and-tricks-watching-your-favorite-videos/ ,
https://support.google.com/youtube/answer/7509567 ,
https://support.google.com/youtube/answer/12820428 ,
https://support.google.com/youtube/answer/12825599 ,
https://support.google.com/youtube/answer/9162927 ,
https://blog.youtube/inside-youtube/design-principles-use-put-creators-center-stage/ ,
https://support.google.com/youtube/thread/445002770 ,
https://developers.google.com/youtube/terms/required-minimum-functionality .
These are documented behaviors, not a claim to proprietary assets, internal
algorithms, exact live-app UX, or physical device parity. Test on the owner device:
portrait -> fullscreen -> exit restored portrait, Back -> mini, close -> portrait
Home, repeat and queue switch preserving position, drag vs scrub, pinch, hold/release,
hidden pause/resume, native Shorts gestures and provider iframe bounds.


### Owner-reported black YouTube viewport regression (26 December)
The installed signed APK showed black Watch and Shorts viewports despite reported
audio. Both use the same Android WebView / iframe route; native Media3 music and
video are separate. Source audit confirmed the app generated a percentage-sized
iframe before the native view had settled, clipped the expanded Watch surface,
disabled provider fullscreen, provided no WebChromeClient custom-view lifecycle,
and placed redundant text navigation buttons outside its viewport. The exact
device-specific compositor/decoder cause is not established by screenshots.
The provider is now mounted after native layout, as an explicit, absolutely sized
iframe with standard API parameters, default window hardware composition and
no expanded Watch clipping. Provider-owned fullscreen uses the actual custom
view with Back and disposal cleanup. Fixed Minimize/Fullscreen and Previous/Next
rows are gone; Back minimizes Watch and the vertical pager navigates Shorts.
Provider load timeout and renderer loss expose an explicit error and retry.
No new extraction, media fetch, music change or playback policy bypass.
Verify on a physical Android device both visible frames and controls, provider
fullscreen entry/exit, Back, and swiping Shorts. JVM/HTML layout tests cannot
establish physical WebView video rendering.
