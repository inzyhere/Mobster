# Player motion architecture

All three player chrome paths use the shared MobsterPlayerMotion gesture/settle model. Continuous drag progress directly interpolates panel bounds; a spring settles only on release or tap. The host retains an active drag node until release, including at anchor endpoints. Compact downward overdrag can dismiss; short gestures return to the original anchor. Artwork still handles audio seek/volume; the header handles audio collapse.

Music mini expands in the current host and reuses MobsterAudioContent with startSession=false. The service remains authoritative for playback, queue, and playhead. Native video mini expands in place with the same PlayerView, offering the existing detailed video/recommendation page separately. Official YouTube host resizes the same visible embed and keeps the mandatory provider controls and minimum dimensions; drag outside the embed on its title row.

Existing separate activities for initial music playback, detailed native/official video playback, playlist navigation and landscape fullscreen have not all been eliminated. Those routes may still hand off playback or recreate a provider view. The full activity header now follows the shared drag progress before handoff. Device verification is required for smoothness, gesture cancellation, playback position and WebView/SurfaceView behavior. No claim of exact YouTube internal implementation.

References: https://developer.android.com/develop/ui/compose/touch-input/pointer-input/drag-composables and https://support.google.com/youtube/answer/9162927.
