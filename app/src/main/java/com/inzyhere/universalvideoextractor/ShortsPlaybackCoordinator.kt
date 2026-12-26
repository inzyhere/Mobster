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
internal class ShortsPlaybackEngine(context: Context) {

    private data class RegisteredSource(
        val mediaItem: MediaItem,
        val mediaSource: MediaSource,
        val index: Int,
        val standbyFactory: (() -> MediaSource)?,
        val quality: Int,
        val sessionGeneration: Long?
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
                !enabled || MobsterInstantPlaybackEngine.speculationPaused() || currentIndex == C.INDEX_UNSET || rankingData == standbyIndex -> null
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
    private val resumeOwner = runCatching { MobsterFeedOwner.capture() }.getOrNull()
    private val resumeGeneration = MobsterSession.sessionGeneration.value
    private var resumeGate = ShortsResumeGate()
    private var lastCheckpoint: Triple<String, Long, Boolean>? = null

    private fun progressKey(mediaId: String): String? {
        val owner = resumeOwner ?: return null
        if (!owner.matchesCurrent() || resumeGeneration != MobsterSession.sessionGeneration.value) return null
        // Stable public page or account-bound Mobster identity only. Never save
        // arbitrary direct/signed media transports, headers or grants.
        if (!MobsterFeedRestore.publicPage(mediaId) && !MobsterCommunityMedia.isReference(mediaId)) return null
        if (MobsterCommunityMedia.isReference(mediaId) && owner.native == null) return null
        val partition = owner.native?.let { "native:$it" } ?: owner.legacy?.let { "legacy:$it" } ?: "guest"
        return LocalPlaybackProgressStore.key("shorts|$partition|$mediaId", null)
    }

    private fun checkpointActiveShort() {
        val mediaId = activeMediaId ?: return
        if (player.currentMediaItem?.mediaId != mediaId ||
            player.isCurrentMediaItemLive || !player.isCurrentMediaItemSeekable) return
        val key = progressKey(mediaId) ?: return
        val pos = player.currentPosition.coerceAtLeast(0L)
        val ended = player.playbackState == Player.STATE_ENDED
        // Do not overwrite a real resume point with an uninitialized decoder.
        if (!ended && pos == 0L && player.playbackState != Player.STATE_READY) return
        val marker = Triple(key,pos,ended)
        if (lastCheckpoint == marker) return
        LocalPlaybackProgressStore.save(appContext,key,pos,player.duration.coerceAtLeast(0L),ended)
        lastCheckpoint = marker
    }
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
    private var standbyLoadControl: MobsterDynamicLoadControl? = null
    private var standbyId: String? = null
    private var standbyFailed = false
    private var lastStandbyAttempt: String? = null
    private var released = false
    private var playbackRequested = false
    var activeQuality: Int by mutableStateOf(0)
        private set
    private val decoderInstances by lazy { ShortsPoolPolicy.decoderInstances() }
    private val adaptiveOwner = ShortsAdaptiveOwner<ExoPlayer, MobsterAdaptiveQualityController> {
        it.release()
    }.apply {
        bind(primary) { MobsterAdaptiveQualityController(appContext, primary, "shorts", dynamicLoadControl) }
    }

    private fun bindActiveAdaptiveController() {
        val active = player
        val control = if (active === primary) dynamicLoadControl else checkNotNull(standbyLoadControl)
        adaptiveOwner.bind(active) {
            MobsterAdaptiveQualityController(appContext, active, "shorts", control)
        }.refreshPolicy()
    }

    private fun selectPlayer(next: ExoPlayer) {
        if (player === next) return
        adaptiveOwner.clear()
        player = next
    }

    private fun discardStandby() {
        val spare = standby ?: return
        if (spare === player) return
        standby = null
        standbyLoadControl = null
        standbyId = null
        preloadPolicy.standbyIndex = C.INDEX_UNSET
        adaptiveOwner.clearIfOwnedBy(spare)
        spare.playWhenReady = false
        spare.release()
        preloadManager.invalidate()
    }

    private fun poolAllowed(): Boolean = !standbyFailed &&
        !MobsterInstantPlaybackEngine.speculationPaused() && tuning.preloadDepth >= 2 &&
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
            val spareControl = MobsterDynamicLoadControl(1_000, 3_000, 350, 900,
                3 * 1024 * 1024, prioritizeTimeOverSize = false)
            val spare = ExoPlayer.Builder(appContext, DefaultRenderersFactory(appContext)
                .setEnableDecoderFallback(true))
                .setLoadControl(spareControl)
                .build()
            standby = spare
            standbyLoadControl = spareControl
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
                    if (standby !== spare || player === spare) return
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
        val initialSessionGeneration = MobsterSession.sessionGeneration.value
        tuningScope.launch {
            var observedGeneration = initialSessionGeneration
            MobsterSession.sessionGeneration.collect { generation ->
                if (generation != observedGeneration) {
                    observedGeneration = generation
                    resetFeed()
                }
            }
        }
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
                    adaptiveOwner.controller?.refreshPolicy()
                    if (!poolAllowed()) discardStandby()
                    preloadManager.invalidate()
                    trimToWindow(preloadPolicy.currentIndex)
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
                 standbyFactory: (() -> MediaSource)? = null, sessionGeneration: Long? = null) {
        val quality = if (mediaItem.localConfiguration?.uri?.let(MobsterCommunityMedia::isAdaptiveUri) == true)
            MobsterCommunityMedia.AUTO_QUALITY else 0
        registerWithQuality(mediaItem,mediaSource,index,standbyFactory,quality,sessionGeneration)
    }

    private fun registerWithQuality(mediaItem: MediaItem, mediaSource: MediaSource, index: Int,
                                    standbyFactory: (() -> MediaSource)?, quality: Int,
                                    sessionGeneration: Long?) {
        if (released) return
        val mediaId = mediaItem.mediaId.ifBlank { mediaItem.localConfiguration?.uri?.toString().orEmpty() }
        if (mediaId.isBlank() || (MediaPlaybackCache.isAccountScoped(mediaId) &&
                sessionGeneration != MobsterSession.sessionGeneration.value)) return

        registered[mediaId]?.let { previous ->
            if (previous.mediaSource === mediaSource && previous.index == index) return
            if (standbyId == mediaId && standby !== player) discardStandby()
            if (activeMediaId == mediaId) {
                player.playWhenReady = false
                player.pause()
                player.stop()
                player.clearMediaItems()
                selectPlayer(primary)
                discardStandby()
                bindActiveAdaptiveController()
                activeMediaId = null
                activeQuality = 0
            }
            preloadManager.remove(previous.mediaSource)
        }
        registered[mediaId] = RegisteredSource(mediaItem, mediaSource, index, standbyFactory, quality, sessionGeneration)
        preloadManager.add(mediaSource, index)
        preloadPolicy.enabled = playbackRequested && !MobsterInstantPlaybackEngine.speculationPaused()
        // Before the first active page, apply the hard count bound without
        // treating an out-of-order resolution as the authoritative center.
        trimToWindow(preloadPolicy.currentIndex)
        preloadManager.invalidate()
        Log.d("MobsterPlaybackMetrics", "shorts_source_registered index=$index sources=${preloadManager.sourceCount}")
    }

    /** Replace only the active native item using an already-authorized fresh grant.
     * No network work here; retain paused state, position, volume and text selection.
     */
    fun switchNativeQuality(mediaId: String, index: Int, raw: String,
                            recovery: Boolean = false): Boolean {
        if (released || activeMediaId != mediaId || player.currentMediaItem?.mediaId != mediaId ||
            !MobsterCommunityMedia.isReference(mediaId) || (!recovery && !player.isCurrentMediaItemSeekable) ||
            player.isCurrentMediaItemLive) return false
        val previous = registered[mediaId] ?: return false
        if (previous.index != index) return false
        val payload = org.json.JSONObject(raw)
        val sessionGeneration = payload.optLong("native_session_generation", -1L)
        if (sessionGeneration != MobsterSession.sessionGeneration.value) return false
        val quality = payload.optInt("selected_quality", Int.MIN_VALUE)
        if (!payload.optBoolean("ok") || quality !in setOf(MobsterCommunityMedia.AUTO_QUALITY,0,144,240,360,480,720,1080))
            return false
        val uri = android.net.Uri.parse(payload.optString("url"))
        if (uri.scheme != "https" || uri.host.isNullOrBlank() || uri.userInfo != null ||
            uri.fragment != null || uri.port !in setOf(-1,443)) return false
        val mime = payload.optString("mime_type")
        if (quality == MobsterCommunityMedia.AUTO_QUALITY) {
            if (mime != MobsterCommunityMedia.HLS_MIME || !MobsterCommunityMedia.isAdaptiveUri(uri)) return false
        } else if (mime !in setOf(MimeTypes.VIDEO_MP4, MimeTypes.VIDEO_WEBM)) return false
        val item = MediaItem.Builder().setMediaId(mediaId).setUri(uri).setMimeType(if (quality == MobsterCommunityMedia.AUTO_QUALITY) MimeTypes.APPLICATION_M3U8 else mime)
            .setSubtitleConfigurations(listOfNotNull(MobsterNativeCaption.configuration(payload,mediaId)))
            .build()
        val source = MediaPlaybackCache.mediaSourceFactory(appContext, playbackIdentity = mediaId,
            sessionGeneration = sessionGeneration,
            nativeHlsDeadlineMs = payload.optLong("native_hls_deadline_ms", 0L).takeIf { it > 0L }).createMediaSource(item)
        val position = player.currentPosition.coerceAtLeast(0L)
        val resume = player.playWhenReady && playbackRequested
        val volume = player.volume
        val parameters = player.trackSelectionParameters.buildUpon()
            .clearOverridesOfType(C.TRACK_TYPE_VIDEO)
            .setMaxVideoSize(Int.MAX_VALUE,Int.MAX_VALUE)
            .setMaxVideoBitrate(Int.MAX_VALUE)
            .build()
        // Register removes the old source and any matching standby. The new
        // source is prepared on primary even when the outgoing clip was paused.
        registerWithQuality(item,source,index,null,quality,sessionGeneration)
        activate(mediaId,index,resume,volume==0f,preparePaused=true,
            startPositionMs=position,restoreParameters=parameters,restoreVolume=volume)
        return activeMediaId == mediaId && activeQuality == quality
    }

    /** Promote only a ready, matching standby; otherwise retain the original Media3 path. */
    fun activate(mediaId: String, index: Int, playWhenReady: Boolean, muted: Boolean,
                 preparePaused: Boolean = false, startPositionMs: Long? = null,
                 restoreParameters: androidx.media3.common.TrackSelectionParameters? = null,
                 restoreVolume: Float? = null): Boolean {
        if (released) return false
        var sourceChanged = false
        val entry = registered[mediaId]?.takeIf {
            !MediaPlaybackCache.isAccountScoped(mediaId) ||
                it.sessionGeneration == MobsterSession.sessionGeneration.value
        }
        if (playWhenReady && !MobsterPlaybackService.permitsNativeShorts()) {
            pause()
            return false
        }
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
        if ((playWhenReady || preparePaused) && entry != null && activeMediaId != mediaId) {
            checkpointActiveShort()
            val resumePosition = resumeGate.initialPosition(startPositionMs) {
                progressKey(mediaId)?.let { LocalPlaybackProgressStore.get(appContext,it)?.resumePositionMs() }
            }
            playbackRequested = false
            player.playWhenReady = false
            player.pause()
            player.stop()
            player.clearMediaItems()
            val spare = standby
            val promote = resumePosition == null && player === primary && spare != null && standbyId == mediaId &&
                spare.playbackState == Player.STATE_READY && poolAllowed()
            if (promote && spare != null) {
                selectPlayer(spare)
                preloadPolicy.standbyIndex = C.INDEX_UNSET
                spare.setAudioAttributes(AudioAttributes.Builder().setUsage(C.USAGE_MEDIA)
                    .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), true)
                Log.d("MobsterPlaybackMetrics", "surface=shorts standby_promoted index=$index")
            } else {
                selectPlayer(primary)
                discardStandby()
                val preloaded = preloadManager.getMediaSource(entry.mediaItem)
                primary.playWhenReady = false
                primary.setMediaSource(preloaded ?: entry.mediaSource)
                resumePosition?.let { primary.seekTo(it) }
                primary.prepare()
                Log.d("MobsterPlaybackMetrics", "surface=shorts source_handoff_preloaded=${preloaded != null} index=$index")
            }
            player.setPlaybackSpeed(1f)
            val defaultSubtitle = entry.mediaItem.localConfiguration?.subtitleConfigurations
                ?.firstOrNull { it.selectionFlags and C.SELECTION_FLAG_DEFAULT != 0 }
            val textSelection = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, defaultSubtitle == null)
            defaultSubtitle?.language?.takeIf { it.isNotBlank() }?.let { textSelection.setPreferredTextLanguage(it) }
            player.trackSelectionParameters = restoreParameters ?: textSelection.build()
            bindActiveAdaptiveController()
            activeQuality = entry.quality
            activeMediaId = mediaId
            sourceChanged = true
        }
        if (preloadPolicy.currentIndex != index) lastStandbyAttempt = null
        preloadPolicy.currentIndex = index
        preloadPolicy.enabled = playWhenReady
        preloadManager.setCurrentPlayingIndex(index)
        preloadManager.invalidate()
        if (playWhenReady) {
            shortsNativeOwnership.claim(this, ::pause)
            playbackRequested = true
            player.volume = restoreVolume ?: if (muted) 0f else 1f
            player.playWhenReady = true
            player.play()
        } else if (activeMediaId == mediaId) {
            restoreVolume?.let { player.volume = it }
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

    fun hasSource(mediaId: String): Boolean = registered[mediaId]?.let {
        !MediaPlaybackCache.isAccountScoped(mediaId) ||
            it.sessionGeneration == MobsterSession.sessionGeneration.value
    } == true

    /** Memory pressure is not a playback stop. Preserve the active primary or
     * promoted standby source, and discard only resources not in active use. */
    fun evictInactiveSources() {
        if (released) return
        preloadPolicy.enabled = false
        discardStandby()
        lastStandbyAttempt = null
        val iterator = registered.entries.iterator()
        while (iterator.hasNext()) {
            val entry = iterator.next()
            if (entry.key == activeMediaId) continue
            preloadManager.remove(entry.value.mediaSource)
            iterator.remove()
        }
        preloadManager.invalidate()
    }

    fun deactivate(mediaId: String, retainStandby: Boolean = false) {
        if (released || activeMediaId != mediaId) return
        shortsNativeOwnership.release(this)
        checkpointActiveShort()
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
        shortsNativeOwnership.release(this)
        checkpointActiveShort()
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
        selectPlayer(primary)
        discardStandby()
        bindActiveAdaptiveController()
        registered.values.forEach { preloadManager.remove(it.mediaSource) }
        registered.clear()
        activeMediaId = null
        activeQuality = 0
        lastStandbyAttempt = null
        preloadPolicy.currentIndex = C.INDEX_UNSET
        preloadManager.invalidate()
    }

    /** Reuse the decoder/preload manager, but discard route-specific transports.
     * A subsequent logical route can restore only its first stable playhead. */
    fun resetForRoute() {
        resetFeed()
        resumeGate = ShortsResumeGate()
        lastCheckpoint = null
    }

    private fun trimToWindow(centerIndex: Int) {
        val evictions = playbackSourceEvictions(
            registered.mapValues { it.value.index }, activeMediaId,
            centerIndex.takeUnless { it == C.INDEX_UNSET },
            minOf(MAX_RETAINED_DISTANCE, preloadDepth)
        )
        evictions.forEach { key ->
            if (standbyId == key) discardStandby()
            registered.remove(key)?.let { preloadManager.remove(it.mediaSource) }
        }
    }

    fun release() {
        if (released) return
        shortsNativeOwnership.release(this)
        checkpointActiveShort()
        released = true
        tuningScope.cancel()
        adaptiveOwner.clear()
        playbackRequested = false
        player.playWhenReady = false
        player.pause()
        player.stop()
        player.clearMediaItems()
        selectPlayer(primary)
        discardStandby()
        preloadManager.release()
        primary.release()
        registered.clear()
        activeMediaId = null
    }

    private companion object {
        const val MAX_RETAINED_DISTANCE = 2
    }
}
