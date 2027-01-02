@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.content.Context
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.Player
import androidx.media3.common.PlaybackException
import kotlinx.coroutines.delay
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.source.preload.DefaultPreloadManager
import androidx.media3.exoplayer.source.preload.PreloadManagerListener
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.preload.TargetPreloadStatusControl
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch

/**
 * Owns a primary Shorts player, its Media3 preload manager, and one optional standby.
 *
 * Feed pages register resolved MediaSources (including provider-specific headers,
 * merged audio/video and subtitle tracks) with their stable feed index. The shared
 * device/network policy preloads one or two upcoming items; the same builder creates
 * the player so Media3 can hand preloaded sources to playback without rebuilding them.
 *
 * All public methods must be called on the player's application looper.
 */
@OptIn(UnstableApi::class)
internal class ShortsPlaybackCoordinator(context: Context) {

    private data class RegisteredSource(
        val mediaItem: MediaItem,
        val mediaSource: MediaSource,
        val index: Int,
        val standbyFactory: (() -> MediaSource)?
    )

    private class FeedPreloadPolicy(@Volatile var tuning: MobsterInstantPlaybackEngine.Tuning) : TargetPreloadStatusControl<Int> {
        @Volatile
        var currentIndex: Int = C.INDEX_UNSET
        @Volatile var standbyIndex: Int = C.INDEX_UNSET
        @Volatile var enabled: Boolean = false

        override fun getTargetPreloadStatus(
            rankingData: Int
        ): TargetPreloadStatusControl.PreloadStatus? {
            val distance = rankingData - currentIndex
            return when {
                !enabled || currentIndex == C.INDEX_UNSET || rankingData == standbyIndex -> null
                distance == 1 -> DefaultPreloadManager.Status(
                    DefaultPreloadManager.Status.STAGE_LOADED_FOR_DURATION_MS,
                    tuning.nextPreloadMs
                )
                distance == 2 && tuning.preloadDepth >= 2 -> DefaultPreloadManager.Status(
                    DefaultPreloadManager.Status.STAGE_LOADED_FOR_DURATION_MS,
                    tuning.secondPreloadMs
                )
                // Do not spend network or decoder resources preloading backward pages.
                else -> null
            }
        }
    }

    private val appContext = context.applicationContext
    @Volatile private var tuning = MobsterInstantPlaybackEngine.tuning(appContext)
    val preloadDepth: Int get() = tuning.preloadDepth
    private val tuningScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val preloadPolicy = FeedPreloadPolicy(tuning)
    private val registered = LinkedHashMap<String, RegisteredSource>()
    var activeMediaId: String? by mutableStateOf(null)
        private set

    private val dynamicLoadControl = MobsterDynamicLoadControl(
        tuning.minBufferMs,
        tuning.maxBufferMs,
        tuning.playbackBufferMs,
        tuning.rebufferMs,
        if (tuning.preloadDepth >= 2) 12 * 1024 * 1024 else 8 * 1024 * 1024
    )

    private val renderersFactory = DefaultRenderersFactory(appContext)
        .setEnableDecoderFallback(true)
        .setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_PREFER)

    private val builder = DefaultPreloadManager.Builder(appContext, preloadPolicy)
        .setLoadControl(dynamicLoadControl)
        .setRenderersFactory(renderersFactory)

    val preloadManager: DefaultPreloadManager = builder.build()
    private val primary: ExoPlayer = builder.buildExoPlayer().apply {
        setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
                .build(),
            true
        )
        setHandleAudioBecomingNoisy(true)
        // Prefer AVC when the manifest exposes it; retain Media3 decoder
        // fallback and use the device-supported track groups for the final cap.
        trackSelectionParameters = trackSelectionParameters.buildUpon()
            .setPreferredVideoMimeType(MimeTypes.VIDEO_H264)
            .build()
    }
    var player: ExoPlayer by mutableStateOf(primary)
        private set
    private var standby: ExoPlayer? = null
    private var standbyId: String? = null
    private var standbyFailed = false
    private var lastStandbyAttempt: String? = null
    private var released = false
    private var playbackRequested = false
    private val decoderInstances by lazy { ShortsPoolPolicy.decoderInstances() }
    private val adaptiveQualityController =
        MobsterAdaptiveQualityController(appContext, primary, "shorts", dynamicLoadControl)

    private fun discardStandby() {
        val spare = standby ?: return
        if (spare === player) return
        standby = null
        standbyId = null
        preloadPolicy.standbyIndex = C.INDEX_UNSET
        spare.playWhenReady = false
        spare.release()
        preloadManager.invalidate()
    }

    private fun poolAllowed(): Boolean = !standbyFailed && tuning.preloadDepth >= 2 &&
        ShortsPoolPolicy.eligible(appContext, tuning.fastNetwork, decoderInstances)

    private fun warmNext() {
        if (released || player !== primary || !poolAllowed()) {
            discardStandby()
            return
        }
        // A pager handoff briefly clears playbackRequested before the next page
        // activates. Explicit pause/background paths discard the standby themselves.
        if (!playbackRequested) return
        if (primary.playbackState != Player.STATE_READY || !primary.isPlaying ||
            primary.bufferedPosition - primary.currentPosition < 5_000L) {
            // A ready spare is paused and already buffered. Avoid throwing it
            // away just because the current video briefly has less buffer.
            if (standby?.playbackState != Player.STATE_READY) discardStandby()
            return
        }
        val next = registered.entries.firstOrNull {
            it.value.index == preloadPolicy.currentIndex + 1 && it.value.standbyFactory != null
        } ?: run { discardStandby(); return }
        if (standbyId == next.key || lastStandbyAttempt == next.key) return
        discardStandby()
        lastStandbyAttempt = next.key
        try {
            val spare = ExoPlayer.Builder(appContext, DefaultRenderersFactory(appContext)
                .setEnableDecoderFallback(true))
                .setLoadControl(MobsterDynamicLoadControl(1_000, 3_000, 350, 900,
                    3 * 1024 * 1024, prioritizeTimeOverSize = false))
                .build()
            standby = spare
            standbyId = next.key
            preloadPolicy.standbyIndex = next.value.index
            preloadManager.invalidate()
            spare.volume = 0f
            spare.playWhenReady = false
            spare.setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), false)
            spare.setHandleAudioBecomingNoisy(true)
            spare.trackSelectionParameters = spare.trackSelectionParameters.buildUpon()
                .setPreferredVideoMimeType(MimeTypes.VIDEO_H264)
                .setMaxVideoSize(854, 854).setMaxVideoBitrate(1_500_000).build()
            spare.addListener(object : Player.Listener {
                override fun onPlayerError(error: PlaybackException) {
                    if (standby !== spare) return
                    standbyFailed = true
                    Log.w("MobsterPlaybackMetrics", "surface=shorts standby_error code=${error.errorCode}")
                    // Release outside the Media3 listener dispatch. An active
                    // promoted player remains owned by the normal recovery path.
                    tuningScope.launch {
                        delay(1)
                        if (!released && standby === spare && player !== spare) discardStandby()
                    }
                }
            })
            spare.setMediaSource(next.value.standbyFactory!!.invoke())
            spare.prepare()
            Log.d("MobsterPlaybackMetrics", "surface=shorts standby_prepare index=${next.value.index}")
        } catch (error: Exception) {
            standbyFailed = true
            discardStandby()
            Log.w("MobsterPlaybackMetrics", "surface=shorts standby_disabled type=${error.javaClass.simpleName}")
        }
    }

    init {
        tuningScope.launch {
            while (true) {
                delay(1_000)
                warmNext()
            }
        }
        tuningScope.launch {
            MobsterInstantPlaybackEngine.observeTuning(appContext).collect { updated ->
                if (updated != tuning) {
                    tuning = updated
                    preloadPolicy.tuning = updated
                    dynamicLoadControl.updatePolicy(
                        updated.minBufferMs,
                        updated.maxBufferMs,
                        updated.playbackBufferMs,
                        updated.rebufferMs,
                        if (updated.preloadDepth >= 2) 12 * 1024 * 1024 else 8 * 1024 * 1024,
                        prioritizeTimeOverSize = true
                    )
                    if (!poolAllowed()) discardStandby()
                    preloadManager.invalidate()
                    if (preloadPolicy.currentIndex != C.INDEX_UNSET) {
                        trimToWindow(preloadPolicy.currentIndex)
                    }
                    Log.i(
                        "MobsterPlaybackMetrics",
                        "surface=shorts preload_policy_updated depth=${updated.preloadDepth}"
                    )
                }
            }
        }
        Log.i(
            "MobsterPlaybackMetrics",
            "engine=instant surface=shorts preload_depth=${preloadDepth} fast_network=${tuning.fastNetwork} " +
                "buffer_ms=${tuning.minBufferMs}/${tuning.maxBufferMs}"
        )
        preloadManager.addListener(object : PreloadManagerListener {
            override fun onCompleted(mediaItem: MediaItem) {
                Log.d(
                    "MobsterPlaybackMetrics",
                    "surface=shorts preload_completed"
                )
            }

            override fun onError(exception: androidx.media3.exoplayer.source.preload.PreloadException) {
                Log.w(
                    "MobsterPlaybackMetrics",
                    "surface=shorts preload_error type=${exception.javaClass.simpleName}"
                )
            }
        })
    }

    /** Register a fully configured source. Duplicate URLs update their feed ranking. */
    fun register(mediaItem: MediaItem, mediaSource: MediaSource, index: Int,
                 standbyFactory: (() -> MediaSource)? = null) {
        if (released) return
        val mediaId = mediaItem.mediaId.ifBlank { mediaItem.localConfiguration?.uri?.toString().orEmpty() }
        if (mediaId.isBlank()) return

        registered[mediaId]?.let { previous ->
            if (previous.mediaSource === mediaSource && previous.index == index) return
            if (standbyId == mediaId && standby !== player) discardStandby()
            if (activeMediaId == mediaId) {
                player.playWhenReady = false
                player.pause()
                player.stop()
                player.clearMediaItems()
                player = primary
                discardStandby()
                activeMediaId = null
            }
            preloadManager.remove(previous.mediaSource)
        }
        registered[mediaId] = RegisteredSource(mediaItem, mediaSource, index, standbyFactory)
        preloadManager.add(mediaSource, index)
        preloadManager.invalidate()
        // Before the first page activates there is no authoritative center index.
        // Trimming around whichever async resolution finishes last can evict the
        // actual first-visible source when offscreen pages resolve out of order.
        // The first activate() establishes the center and applies the bounded window.
        if (preloadPolicy.currentIndex != C.INDEX_UNSET) {
            trimToWindow(preloadPolicy.currentIndex)
        }
        Log.d("MobsterPlaybackMetrics", "shorts_source_registered index=$index sources=${preloadManager.sourceCount}")
    }

    /** Promote only a ready, matching standby; otherwise retain the original Media3 path. */
    fun activate(mediaId: String, index: Int, playWhenReady: Boolean, muted: Boolean): Boolean {
        if (released) return false
        var sourceChanged = false
        val entry = registered[mediaId]
        if (playWhenReady && entry == null) {
            pause()
            // Move the preload window before the newly visible page resolves.
            // Otherwise register() can evict that page against the old center
            // after a fast swipe spanning more than the retained distance.
            preloadPolicy.currentIndex = index
            preloadManager.setCurrentPlayingIndex(index)
            trimToWindow(index)
            return false
        }
        if (playWhenReady && entry != null && activeMediaId != mediaId) {
            playbackRequested = false
            player.playWhenReady = false
            player.pause()
            player.stop()
            player.clearMediaItems()
            val spare = standby
            val promote = player === primary && spare != null && standbyId == mediaId &&
                spare.playbackState == Player.STATE_READY && poolAllowed()
            if (promote && spare != null) {
                player = spare
                preloadPolicy.standbyIndex = C.INDEX_UNSET
                spare.setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA)
                    .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), true)
                Log.d("MobsterPlaybackMetrics", "surface=shorts standby_promoted index=$index")
            } else {
                player = primary
                discardStandby()
                val preloaded = preloadManager.getMediaSource(entry.mediaItem)
                primary.setMediaSource(preloaded ?: entry.mediaSource)
                primary.prepare()
                Log.d("MobsterPlaybackMetrics", "surface=shorts source_handoff_preloaded=${preloaded != null} index=$index")
            }
            val defaultSubtitle = entry.mediaItem.localConfiguration?.subtitleConfigurations
                ?.firstOrNull { it.selectionFlags and C.SELECTION_FLAG_DEFAULT != 0 }
            val textSelection = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, defaultSubtitle == null)
            defaultSubtitle?.language?.takeIf { it.isNotBlank() }?.let { textSelection.setPreferredTextLanguage(it) }
            player.trackSelectionParameters = textSelection.build()
            activeMediaId = mediaId
            sourceChanged = true
        }
        if (preloadPolicy.currentIndex != index) lastStandbyAttempt = null
        preloadPolicy.currentIndex = index
        preloadPolicy.enabled = playWhenReady
        preloadManager.setCurrentPlayingIndex(index)
        preloadManager.invalidate()
        if (playWhenReady) {
            playbackRequested = true
            player.volume = if (muted) 0f else 1f
            player.playWhenReady = true
            player.play()
        } else if (activeMediaId == mediaId) {
            pause()
        }
        trimToWindow(index)
        return sourceChanged
    }

    /** Update the authoritative visible index even before its stream is ready. */
    fun awaitingSource(index: Int) {
        if (released) return
        pause()
        if (preloadPolicy.currentIndex != index) lastStandbyAttempt = null
        preloadPolicy.currentIndex = index
        preloadManager.setCurrentPlayingIndex(index)
        trimToWindow(index)
        preloadManager.invalidate()
    }

    fun hasSource(mediaId: String): Boolean = registered.containsKey(mediaId)

    fun deactivate(mediaId: String, retainStandby: Boolean = false) {
        if (released || activeMediaId != mediaId) return
        playbackRequested = false
        player.playWhenReady = false
        player.pause()
        if (!retainStandby) {
            preloadPolicy.enabled = false
            discardStandby()
            preloadManager.invalidate()
        }
    }

    fun pause() {
        if (released) return
        playbackRequested = false
        player.playWhenReady = false
        player.pause()
        preloadPolicy.enabled = false
        discardStandby()
        preloadManager.invalidate()
    }

    /**
     * Drop every source from the previous discovery generation before a refresh.
     * Feed indices are reused after refresh, so stale entries must not remain
     * ranked beside the new feed's items.
     */
    fun resetFeed() {
        if (released) return
        pause()
        player.stop()
        player.clearMediaItems()
        player = primary
        discardStandby()
        registered.values.forEach { preloadManager.remove(it.mediaSource) }
        registered.clear()
        activeMediaId = null
        lastStandbyAttempt = null
        preloadPolicy.currentIndex = C.INDEX_UNSET
        preloadManager.invalidate()
    }

    private fun trimToWindow(centerIndex: Int) {
        val iterator = registered.entries.iterator()
        while (iterator.hasNext()) {
            val entry = iterator.next()
            if (entry.key != activeMediaId && kotlin.math.abs(entry.value.index - centerIndex) > minOf(MAX_RETAINED_DISTANCE, preloadDepth)) {
                if (standbyId == entry.key) discardStandby()
                preloadManager.remove(entry.value.mediaSource)
                iterator.remove()
            }
        }
    }

    fun release() {
        if (released) return
        released = true
        tuningScope.cancel()
        playbackRequested = false
        player.playWhenReady = false
        player.pause()
        player.stop()
        player.clearMediaItems()
        player = primary
        discardStandby()
        adaptiveQualityController.release()
        preloadManager.release()
        primary.release()
        registered.clear()
        activeMediaId = null
    }

    private companion object {
        const val MAX_RETAINED_DISTANCE = 2
    }
}
