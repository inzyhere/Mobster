# Native video presentation

Regular video uses the player and media session in MobsterPlaybackService. VideoPresentation adds a Compose view to the requesting activity. The internal watch request never goes through Android intent resolution. Music retains its own layout and queue. Shorts pauses its coordinator while the watch view is active.

## Source and view lifetimes

PlaybackStreamResolver checks direct media, account-scoped grants and the public adapter registry. VideoSource constructs a single or merged Media3 source with the correct headers per track. Provider availability depends on public access, supported codecs and the extractor. A failed extraction offers retry. The browser is for browsing and link discovery.

NativeWatchScreen keeps its player view mounted across compact, expanded and fullscreen states. Inline cards and navigation mini players may replace the view. Before reusing the session, the binder checks the page, catalog identity, playback state and errors. Reattachment must preserve pause, track selection and playback rate.

ForegroundMedia binds the same engine for protected live rooms and moderation. These sources have foreground-only access and do not publish a session or a restore descriptor.

## Interaction checks

MobsterPlayerMotion applies drag deltas immediately. Velocity and distance determine the release anchor. A downward swipe from compact can dismiss the session. A new drag cancels the settling spring.

On a device, verify view attachment and frame continuity while paused, buffering, seeking and playing. Repeat with captions and a quality limit. Check landscape entry and exit, returning from search, closing the mini player, account changes, Music takeover and Shorts audio focus. Robolectric tests cover the binder and gesture decisions but cannot verify hardware rendering or audio output.

[Media3 sessions](https://developer.android.com/media/media3/session/background-playback) · [Compose gestures](https://developer.android.com/develop/ui/compose/touch-input/pointer-input/drag-composables)
