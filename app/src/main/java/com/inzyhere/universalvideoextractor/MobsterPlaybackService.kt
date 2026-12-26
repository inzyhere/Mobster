@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.os.Binder
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import android.os.IBinder
import android.os.Handler
import android.os.SystemClock
import android.os.Looper
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.security.MessageDigest
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.exoplayer.source.MergingMediaSource
import org.json.JSONObject
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.exoplayer.source.preload.DefaultPreloadManager
import androidx.media3.exoplayer.source.preload.PreloadManagerListener
import androidx.media3.exoplayer.source.preload.TargetPreloadStatusControl
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService

/**
 * Owns the app's primary player independently of VideoRequest.
 * The UI binds locally for rendering while MediaSession exposes system controls
 * and allows playback to survive Activity teardown.
 */
@OptIn(UnstableApi::class)
class MobsterPlaybackService : MediaSessionService() {
    private class HomePreloadPolicy(@Volatile var tuning: MobsterInstantPlaybackEngine.Tuning) : TargetPreloadStatusControl<Int> {
        @Volatile var currentIndex: Int = C.INDEX_UNSET
        @Volatile var audioWarmRank = C.INDEX_UNSET
        override fun getTargetPreloadStatus(
            rankingData: Int
        ): TargetPreloadStatusControl.PreloadStatus? {
            if (audioWarmRank != C.INDEX_UNSET) return if (rankingData == audioWarmRank)
                DefaultPreloadManager.Status(DefaultPreloadManager.Status.STAGE_LOADED_FOR_DURATION_MS,
                    MobsterAudioWarmupPolicy.PRELOAD_MS) else null
            if (currentIndex == C.INDEX_UNSET) return null
            return when (rankingData - currentIndex) {
                1 -> DefaultPreloadManager.Status(
                    DefaultPreloadManager.Status.STAGE_LOADED_FOR_DURATION_MS,
                    tuning.nextPreloadMs
                )
                2 -> if (tuning.preloadDepth >= 2) DefaultPreloadManager.Status(
                    DefaultPreloadManager.Status.STAGE_LOADED_FOR_DURATION_MS,
                    tuning.secondPreloadMs
                ) else null
                else -> null
            }
        }
    }

    private data class HomeRegisteredSource(
        val item: MediaItem,
        val source: MediaSource,
        val index: Int,
        val transportFingerprint: String?,
        val expiresAtMs: Long,
        val sessionGeneration: Long? = null
    )

    private lateinit var player: ExoPlayer
    private lateinit var preloadManager: DefaultPreloadManager
    private lateinit var dynamicLoadControl: MobsterDynamicLoadControl
    private var adaptiveQualityController: MobsterAdaptiveQualityController? = null
    private val playbackTuning by lazy(LazyThreadSafetyMode.NONE) { MobsterInstantPlaybackEngine.tuning(this) }
    private val homePreloadPolicy by lazy(LazyThreadSafetyMode.NONE) { HomePreloadPolicy(playbackTuning) }
    @Volatile private var adaptiveTuning: MobsterInstantPlaybackEngine.Tuning? = null
    private fun currentPlaybackTuning() = adaptiveTuning ?: playbackTuning
    private val preloadedHomeSources = LinkedHashMap<String, HomeRegisteredSource>()
    private var intentCurrentIndex: Int = C.INDEX_UNSET
    private var mediaSession: MediaSession? = null
    private var activePlaybackKey: String? = null
    // Local-only occurrence progress. Never use a content URI as a playlist resume identity.
    private var activeOfflineProgressKey: String? = null
    private var activeCatalogContext: CatalogContentContext? = null
    private var activeNativeSessionGeneration: Long? = null
    private val restrictedOwner = MutableStateFlow<Any?>(null)
    @Volatile private var prepareStartedAtMs: Long = 0L
    private var bufferingStartedAtMs: Long = 0L
    private var bufferingEventCount: Int = 0
    private var totalBufferingMs: Long = 0L
    private val localBinder = LocalBinder()
    private val preferences by lazy { getSharedPreferences("mobster_playback_state", MODE_PRIVATE) }
    private val progressHandler = Handler(Looper.getMainLooper())
    private var destroying = false
    private val restoreScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private var restoreJob: Job? = null
    private var musicSignalKey: String? = null
    private var musicSignalOwner: String? = null
    private var musicEvidence = WatchEvidenceMeter(maxSampleGapMs=3500L)
    private var musicStarted = false
    private fun sendMusicEvent(key: String, event: String, duration: Long = 0L, owner: String? = MobsterSession.accountId.value) {
        if (MobsterMusicFeedApi.contentId(key) == null) return
        restoreScope.launch {
            try { MobsterMusicFeedApi.event(key, event, duration, owner) }
            catch (e: CancellationException) { throw e } catch (_: Exception) { }
        }
    }
    private fun recordMusicListening(force: Boolean = false) {
        val key=activePlaybackKey
        val session=audioUiSession.value
        val owner=session?.feedOwner
        if (musicSignalKey!=key || musicSignalOwner!=owner) {
            musicSignalKey=key; musicSignalOwner=owner
            musicEvidence=WatchEvidenceMeter(maxSampleGapMs=3500L)
            musicStarted=false
        }
        if (key==null || !activeAudioOnly || session?.playbackKey!=key ||
            MobsterMusicFeedApi.contentId(key)==null || owner!=MobsterSession.accountId.value ||
            player.currentMediaItem?.mediaId!=key) {
            musicEvidence.discontinuity()
            return
        }
        val playing=player.isPlaying
        musicEvidence.sample(SystemClock.elapsedRealtime(),player.currentPosition,playing,player.playbackParameters.speed)
        if(playing && !musicStarted) {
            musicStarted=true
            sendMusicEvent(key,"watch_start",owner=owner)
        }
        musicEvidence.takeReport(force,minimumSeconds=15L)?.let {
            sendMusicEvent(key,"watch_duration",it*1000L,owner)
        }
        if(!playing) musicEvidence.discontinuity()
    }
    private val checkpoint = object : Runnable {
        override fun run() {
            if (destroying) return
            persistPlaybackPosition()
            recordMusicListening()
            maybeWarmNextAudio()
            progressHandler.postDelayed(this, 3_000L)
        }
    }

    @Volatile private var activeAudioOnly: Boolean = false
    private fun ownsMusic(): Boolean = activeAudioOnly || audioUiSession.value != null
    private var musicSessionPlayer: MusicSessionPlayer? = null

    // The actual ExoPlayer keeps one authorized rendition at a time. Expose the
    // service-owned music timeline's transport commands to notification/headset
    // controls without populating Media3 with unresolved or stale URLs.
    private inner class MusicSessionPlayer : androidx.media3.common.ForwardingSimpleBasePlayer(this@MobsterPlaybackService.player) {
        override fun getState(): androidx.media3.common.SimpleBasePlayer.State {
            val state = super.getState()
            val session = audioUiSession.value ?: return state
            val next = session.queue.isNotEmpty() || (session.repeatMode == 2 && session.history.isNotEmpty())
            val commands = state.availableCommands.buildUpon()
                .remove(Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM)
                .remove(Player.COMMAND_SEEK_TO_NEXT)
                .remove(Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM)
                .add(Player.COMMAND_SEEK_TO_PREVIOUS)
                .addIf(Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM, session.history.isNotEmpty())
                .addIf(Player.COMMAND_SEEK_TO_NEXT, next)
                .addIf(Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM, next)
                .remove(Player.COMMAND_CHANGE_MEDIA_ITEMS)
                .remove(Player.COMMAND_SEEK_TO_MEDIA_ITEM)
                .build()
            return state.buildUpon().setAvailableCommands(commands)
                .setRepeatMode(session.repeatMode).setShuffleModeEnabled(session.shuffle).build()
        }

        override fun handleSeek(mediaItemIndex: Int, positionMs: Long, seekCommand: Int):
            com.google.common.util.concurrent.ListenableFuture<*> {
            if (audioUiSession.value == null) return super.handleSeek(mediaItemIndex, positionMs, seekCommand)
            when (seekCommand) {
                Player.COMMAND_SEEK_TO_NEXT, Player.COMMAND_SEEK_TO_NEXT_MEDIA_ITEM -> localBinder.nextAudio()
                Player.COMMAND_SEEK_TO_PREVIOUS, Player.COMMAND_SEEK_TO_PREVIOUS_MEDIA_ITEM -> localBinder.previousAudio()
                else -> return super.handleSeek(mediaItemIndex, positionMs, seekCommand)
            }
            return com.google.common.util.concurrent.Futures.immediateVoidFuture()
        }

        override fun handleSetPlayWhenReady(playWhenReady: Boolean): com.google.common.util.concurrent.ListenableFuture<*> {
            if (audioUiSession.value == null) return super.handleSetPlayWhenReady(playWhenReady)
            if (playWhenReady) localBinder.resumeAudio() else localBinder.pauseAudio()
            return com.google.common.util.concurrent.Futures.immediateVoidFuture()
        }

        override fun handleSetRepeatMode(repeatMode: Int): com.google.common.util.concurrent.ListenableFuture<*> {
            if (audioUiSession.value == null) return super.handleSetRepeatMode(repeatMode)
            updateAudioTimeline { it.copy(repeatMode = repeatMode) }
            return com.google.common.util.concurrent.Futures.immediateVoidFuture()
        }

        override fun handleSetShuffleModeEnabled(shuffleModeEnabled: Boolean): com.google.common.util.concurrent.ListenableFuture<*> {
            if (audioUiSession.value == null) return super.handleSetShuffleModeEnabled(shuffleModeEnabled)
            updateAudioTimeline { if (it.shuffle == shuffleModeEnabled) it else it.toggleShuffle() }
            return com.google.common.util.concurrent.Futures.immediateVoidFuture()
        }

        fun refreshTimeline() = invalidateState()
    }

    private fun ensureMediaSession() {
        val exposed: Player = if (audioUiSession.value != null)
            musicSessionPlayer ?: MusicSessionPlayer().also { musicSessionPlayer = it }
        else player
        val existing = mediaSession
        if (existing == null) mediaSession = MediaSession.Builder(this, exposed).build()
        else if (existing.player !== exposed) existing.setPlayer(exposed)
    }
    internal enum class QueueInsertResult { ADDED, NO_SESSION, REJECTED }

    internal data class AudioUiSession(
        val playbackKey: String,
        val timeline: MusicTimeline<PlayerQueueItem>,
        val localUri: android.net.Uri? = null,
        val feedOwner: String? = null,
        val loading: Boolean = true,
        val error: String = "",
        val sessionGeneration: Long = MobsterSession.sessionGeneration.value,
        val recovered: Boolean = false,
        val recoveryPositionMs: Long = 0L,
        val playRequested: Boolean = true
    ) {
        val track get() = timeline.current.track
        val queue get() = timeline.upcoming.map { it.track }
        val history get() = timeline.past.map { it.track }
        val shuffle get() = timeline.shuffle
        val repeatMode get() = timeline.repeatMode
    }
    private val audioUiSession = MutableStateFlow<AudioUiSession?>(null)
    // A decoder handoff is not a queue dismissal. Retain only logical track
    // identity/timeline, never the previous resolved media source or grant.
    private var suspendedAudioUiSession: AudioUiSession? = null
    // Timer follows music playback, not a composable or individual track.
    private val musicSleepDeadline = MutableStateFlow<Long?>(null)
    private var musicSleepJob: Job? = null

    private fun cancelMusicSleepTimer() {
        musicSleepJob?.cancel()
        musicSleepJob = null
        musicSleepDeadline.value = null
    }

    private fun setMusicSleepTimer(minutes: Int) {
        cancelMusicSleepTimer()
        if (minutes !in 1..120 || audioUiSession.value == null) return
        val deadline = SystemClock.elapsedRealtime() + minutes * 60_000L
        musicSleepDeadline.value = deadline
        musicSleepJob = restoreScope.launch {
            kotlinx.coroutines.delay((deadline - SystemClock.elapsedRealtime()).coerceAtLeast(0L))
            if (musicSleepDeadline.value == deadline && audioUiSession.value != null) {
                musicSleepDeadline.value = null
                localBinder.pauseAudio()
            }
        }
    }

    private var audioLoadJob: Job? = null
    private var audioGeneration = 0L
    private var refreshableAudioGeneration = -1L
    private var audioStartupStarted = 0L
    private var audioStartupKey: String? = null
    private var metricPlayedKey: String? = null
    private var metricBufferStarted = 0L
    private data class WarmAudio(val key: String, val owner: String?, val generation: Long,
        val issuedAt: Long, val payload: JSONObject, val item: MediaItem, val source: MediaSource,
        val rank: Int)
    private var warmAudio: WarmAudio? = null
    private var activeWarmAudio: WarmAudio? = null
    private var audioWarmJob: Job? = null
    private var attemptedAudioGeneration = -1L
    private var warmHandoff: WarmAudio? = null

    private fun clearAudioWarmup(preserveHandoff: Boolean = false) {
        audioWarmJob?.cancel()
        audioWarmJob = null
        val pending = warmAudio
        warmAudio = null
        if (::preloadManager.isInitialized) {
            pending?.let { preloadManager.remove(it.source) }
            if (!preserveHandoff && homePreloadPolicy.audioWarmRank != C.INDEX_UNSET) {
                homePreloadPolicy.audioWarmRank = C.INDEX_UNSET
                preloadManager.invalidate()
            }
        }
    }

    // Call only after the player has detached the previously promoted source.
    private fun releaseActiveWarmAudio() {
        activeWarmAudio?.let { preloadManager.remove(it.source) }
        activeWarmAudio = null
    }

    private fun maybeWarmNextAudio() {
        val session = audioUiSession.value ?: run { clearAudioWarmup(); return }
        if (MobsterInstantPlaybackEngine.speculationPaused() || !activeAudioOnly || session.loading || session.error.isNotBlank() ||
            activePlaybackKey != session.playbackKey || session.feedOwner != MobsterSession.accountId.value ||
            session.shuffle || session.repeatMode == 1 || !player.isPlaying ||
            !MobsterAudioWarmupPolicy.networkAllowed(this)) {
            clearAudioWarmup()
            return
        }
        val next = session.queue.firstOrNull() ?: run { clearAudioWarmup(); return }
        val nativeNext = MobsterMusicFeedApi.contentId(next.url) != null
        if (!nativeNext && (localAudioUri(next) != null ||
                NativePlaybackAccess.requiresAuthorizedStream(next.url))) { clearAudioWarmup(); return }
        val pending = warmAudio
        if (pending != null && SystemClock.elapsedRealtime() - pending.issuedAt > MobsterAudioWarmupPolicy.MAX_AGE_MS) {
            clearAudioWarmup()
        }
        if (attemptedAudioGeneration == audioGeneration || audioWarmJob?.isActive == true) return
        if (player.duration == C.TIME_UNSET || !MobsterAudioWarmupPolicy.eligible(
                player.duration - player.currentPosition, player.bufferedPosition - player.currentPosition,
                player.isPlaying, session.shuffle, session.repeatMode, true)) return
        val generation = audioGeneration
        val owner = session.feedOwner
        attemptedAudioGeneration = generation
        audioWarmJob = restoreScope.launch {
            try {
                // Don't resolve a remote stream when the next track is already downloaded.
                val downloaded = withContext(Dispatchers.IO) {
                    MobsterOfflineAudioIndex.find(this@MobsterPlaybackService, next.url, owner)
                }
                if (downloaded != null) return@launch
                coroutineContext.ensureActive()
                val payload = if (nativeNext) MobsterMusicFeedApi.resolve(next.url, owner)
                    else JSONObject(PlaybackStreamResolver.resolve(
                        this@MobsterPlaybackService, next.url, "{}", audioOnly = true))
                MobsterAudioStream.normalize(payload)
                if (!payload.optBoolean("ok") || !payload.optString("audio_url").startsWith("https://") ||
                    payload.optBoolean("is_live")) return@launch
                coroutineContext.ensureActive()
                val current = audioUiSession.value
                if (MediaPlaybackCache.isAccountScoped(next.url) &&
                    (session.sessionGeneration != MobsterSession.sessionGeneration.value ||
                        payload.optLong("native_session_generation", -1L) != session.sessionGeneration)) return@launch
                if (MobsterInstantPlaybackEngine.speculationPaused() || generation != audioGeneration || owner != MobsterSession.accountId.value ||
                    current == null || current.shuffle || current.repeatMode == 1 ||
                    current.queue.firstOrNull()?.url != next.url || !player.isPlaying ||
                    !MobsterAudioWarmupPolicy.networkAllowed(this@MobsterPlaybackService)) return@launch
                if (nativeNext && payload.optInt("expiresInSeconds") < 60) return@launch
                if (!nativeNext && PlaybackStreamResolver.cacheTtlMs(payload, System.currentTimeMillis()) <
                    MobsterAudioWarmupPolicy.MAX_AGE_MS + 5_000L) return@launch
                payload.put("title", next.title).put("artist", next.artist.ifBlank { next.uploader })
                    .put("thumbnail", next.thumbnail)
                val item = MobsterAudioStream.mediaItem(payload, next.url)
                // Native catalogue grants are short-lived; speculative bytes use
                // the manager's bounded in-memory allocator, not the disk cache.
                val source = if (nativeNext || MobsterCommunityMedia.isReference(next.url))
                    MediaPlaybackCache.accountScopedSourceFactory(this@MobsterPlaybackService,
                        resolvedAudioHeaders(payload), readTimeoutMs = 5_000,
                        sessionGeneration = payload.getLong("native_session_generation")).createMediaSource(item)
                else MediaPlaybackCache.publicAudioSourceFactory(this@MobsterPlaybackService,
                    resolvedAudioHeaders(payload)).createMediaSource(item)
                val rank = if (activeWarmAudio?.rank == AUDIO_WARM_RANK) AUDIO_WARM_RANK + 1 else AUDIO_WARM_RANK
                val entry = WarmAudio(next.url, owner, generation, SystemClock.elapsedRealtime(), payload, item, source, rank)
                warmAudio = entry
                homePreloadPolicy.audioWarmRank = rank
                preloadManager.add(source, rank)
                preloadManager.setCurrentPlayingIndex(rank - 1)
                preloadManager.invalidate()
                android.util.Log.d("MobsterPlaybackMetrics", "surface=music next_audio_registered")
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                clearAudioWarmup()
                android.util.Log.d("MobsterPlaybackMetrics", "surface=music next_audio_failed type=${e.javaClass.simpleName}")
            }
        }
    }

    private fun takeAudioWarmup(session: AudioUiSession, retry: Boolean): WarmAudio? {
        val pending = warmAudio ?: return null
        if (retry || pending.key != session.playbackKey || pending.generation != audioGeneration ||
            (MediaPlaybackCache.isAccountScoped(pending.key) &&
                pending.payload.optLong("native_session_generation", -1L) != MobsterSession.sessionGeneration.value) ||
            pending.owner != session.feedOwner || pending.owner != MobsterSession.accountId.value ||
            SystemClock.elapsedRealtime() - pending.issuedAt !in 0..MobsterAudioWarmupPolicy.MAX_AGE_MS ||
            !MobsterAudioWarmupPolicy.networkAllowed(this)) return null
        warmAudio = null
        return pending
    }

    private fun clearMusicCheckpoint() {
        suspendedAudioUiSession = null
        preferences.edit().remove(KEY_MUSIC_QUEUE).remove(KEY_MUSIC_QUEUE_SUSPENDED).apply()
    }

    private fun persistMusicQueue(session: AudioUiSession, suspended: Boolean = false) {
        // Never persist signed transports or account grants. An account change invalidates the checkpoint.
        val encrypted = if (session.feedOwner == MobsterSession.accountId.value &&
            session.sessionGeneration == MobsterSession.sessionGeneration.value) runCatching {
            MobsterMusicCheckpoint.encode(session.timeline, session.feedOwner)?.let(::encryptPlaybackDescriptor)
        }.getOrNull() else null
        val edit = preferences.edit()
        if (encrypted == null) edit.remove(KEY_MUSIC_QUEUE).remove(KEY_MUSIC_QUEUE_SUSPENDED)
        else edit.putString(KEY_MUSIC_QUEUE, encrypted).putBoolean(KEY_MUSIC_QUEUE_SUSPENDED, suspended)
        edit.apply()
    }

    private fun readMusicQueue(): AudioUiSession? {
        val encrypted = preferences.getString(KEY_MUSIC_QUEUE, null) ?: return null
        val timeline = runCatching {
            MobsterMusicCheckpoint.decode(decryptPlaybackDescriptor(encrypted), MobsterSession.accountId.value)
        }.getOrNull()
        if (timeline == null) {
            clearMusicCheckpoint()
            return null
        }
        val track = timeline.current.track
        val key = audioKey(track)
        return AudioUiSession(key, timeline, localUri = localAudioUri(track),
            feedOwner = MobsterSession.accountId.value, loading = false, recovered = true, playRequested = false,
            recoveryPositionMs = preferences.getLong(positionKey(key), 0L).coerceAtLeast(0L))
    }

    private fun suspendedMusicQueue(): AudioUiSession? {
        val memory = suspendedAudioUiSession
        if (memory != null) {
            if (memory.feedOwner == MobsterSession.accountId.value &&
                memory.sessionGeneration == MobsterSession.sessionGeneration.value) return memory
            clearMusicCheckpoint()
            return null
        }
        return if (preferences.getBoolean(KEY_MUSIC_QUEUE_SUSPENDED, false)) readMusicQueue() else null
    }

    private fun restoreMusicQueue(allowSuspended: Boolean = false): Boolean {
        val suspended = suspendedAudioUiSession != null || preferences.getBoolean(KEY_MUSIC_QUEUE_SUSPENDED, false)
        if (suspended && !allowSuspended && preferences.contains(KEY_ACTIVE_PLAYBACK_KEY)) return false
        val saved = if (suspended) suspendedMusicQueue() else readMusicQueue()
        if (saved == null) return false
        // Restore only the paused logical queue; acquire a new source on play.
        suspendedAudioUiSession = null
        if (::player.isInitialized) player.pause()
        audioUiSession.value = saved
        persistMusicQueue(saved)
        musicActive.value = true
        return true
    }

    /** Leave the managed music queue available for another music session/mini
     * player, but release the underlying decoder and pending source resolution. */
    private fun suspendMusicQueueForVideo() {
        val active = audioUiSession.value
        if (active != null && active.feedOwner == MobsterSession.accountId.value &&
            active.sessionGeneration == MobsterSession.sessionGeneration.value &&
            (listOf(active.track) + active.queue + active.history).all { track ->
                MobsterPlaybackRouter.youtubeVideoId(track.url) == null &&
                    (MobsterSavedMusic.canStore(track.url) || localAudioUri(track) != null)
            }) {
            persistPlaybackPosition()
            val position = if (activePlaybackKey == active.playbackKey && activeAudioOnly)
                player.currentPosition.coerceAtLeast(0L) else active.recoveryPositionMs
            val saved = active.copy(loading = false, playRequested = false,
                recovered = true, recoveryPositionMs = position)
            suspendedAudioUiSession = saved
            // Once the music decoder is yielded, the old audio descriptor must
            // no longer be treated as a restorable *video* after process death.
            if (activeAudioOnly) clearSavedPlayback()
            persistMusicQueue(saved, suspended = true)
        } else if (active != null) {
            clearMusicCheckpoint()
        }
        cancelAudioQueue(preserveCheckpoint = true)
        musicActive.value = false
    }

    private suspend fun resolveRecoveredNative(track: PlayerQueueItem, session: AudioUiSession): JSONObject {
        return try { MobsterMusicFeedApi.resolve(track.url, session.feedOwner) }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) {
            if (!session.recovered || session.feedOwner != MobsterSession.accountId.value ||
                session.sessionGeneration != MobsterSession.sessionGeneration.value) throw e
            // Reacquire eligibility via the normal discovery endpoint; never restore a bearer grant.
            val query = track.title.trim().take(100)
            if (query.length < 2) throw e
            val page = MobsterMusicFeedApi.page(session.feedOwner, null, "search:" + query)
            if (page.tracks.none { it.url == track.url }) throw e
            MobsterMusicFeedApi.resolve(track.url, session.feedOwner)
        }
    }

    private fun cancelAudioQueue(preserveCheckpoint: Boolean = false) {
        cancelMusicSleepTimer()
        audioStartupStarted = 0L
        audioStartupKey = null
        clearAudioWarmup()
        warmHandoff?.let { preloadManager.remove(it.source) }
        warmHandoff = null
        audioGeneration++
        audioLoadJob?.cancel()
        audioLoadJob = null
        audioUiSession.value = null
        if (!destroying && ::player.isInitialized && mediaSession?.player === musicSessionPlayer)
            mediaSession?.setPlayer(player)
        musicYieldedToShorts.value = false
        if (!preserveCheckpoint) clearMusicCheckpoint()
    }

    private fun loadAudio(session: AudioUiSession, retry: Boolean = false,
                          restartAtBeginning: Boolean = false) {
        if (MediaPlaybackCache.isAccountScoped(session.track.url) &&
            session.sessionGeneration != MobsterSession.sessionGeneration.value) return
        suspendedAudioUiSession = null
        if (!ownsMusic()) MobsterVideoHandoff.retainNativeForDomainSwitch()
        if (session.playRequested) {
            musicYieldedToShorts.value = false
            shortsNativeOwnership.revoke()
        }
        restrictedOwner.value = null
        recordMusicListening(force = true)
        musicEvidence.discontinuity()
        if(restartAtBeginning) { musicEvidence=WatchEvidenceMeter(maxSampleGapMs=3500L); musicStarted=false }
        val warmed = takeAudioWarmup(session, retry)
        clearAudioWarmup(preserveHandoff = warmed != null)
        warmHandoff?.let { preloadManager.remove(it.source) }
        warmHandoff = warmed
        audioGeneration++
        val generation = audioGeneration
        audioLoadJob?.cancel()
        player.pause()
        player.repeatMode = Player.REPEAT_MODE_OFF
        player.shuffleModeEnabled = false
        persistPlaybackPosition()
        activeOfflineProgressKey = null
        restoreJob?.cancel()
        restoreJob = null
        // A warm handoff can replace the old source directly, without an
        // intermediate stop/clear/prepare cycle. Hide the outgoing identity
        // immediately; an unresolved or failed selection must not expose it.
        if (activePlaybackKey != session.playbackKey) {
            activePlaybackKey = null
            activeCatalogContext = null
            activeNativeSessionGeneration = null
            if (warmed == null) {
                player.stop()
                player.clearMediaItems()
                releaseActiveWarmAudio()
            }
            clearSavedPlayback()
        }
        if (restartAtBeginning) {
            preferences.edit().remove(positionKey(session.playbackKey)).apply()
            if (activePlaybackKey == session.playbackKey) player.seekTo(0L)
        }
        audioUiSession.value = session.copy(loading = true, error = "")
        persistMusicQueue(session)
        musicActive.value = true
        ensureMediaSession()
        audioStartupStarted = MobsterFeedMetrics.now()
        audioStartupKey = session.playbackKey
        audioLoadJob = restoreScope.launch {
            try {
                val track = session.track
                val explicitLocal = session.localUri?.takeIf { localAudioUri(track) != null }
                val offlineUri = explicitLocal ?: withContext(Dispatchers.IO) {
                    MobsterOfflineAudioIndex.find(this@MobsterPlaybackService, track.url, session.feedOwner)
                }
                coroutineContext.ensureActive()
                if (generation != audioGeneration ||
                    (MediaPlaybackCache.isAccountScoped(track.url) &&
                        session.sessionGeneration != MobsterSession.sessionGeneration.value)) return@launch
                if ((MobsterMusicFeedApi.contentId(track.url) != null || MobsterCommunityMedia.isReference(track.url)) &&
                    session.feedOwner != MobsterSession.accountId.value) {
                    audioUiSession.value = audioUiSession.value?.copy(loading = false, error = "Account changed. Reopen Music.")
                    return@launch
                }
                if (offlineUri != null) {
                    localBinder.playLocalMedia(offlineUri, track.title, session.playbackKey, true, managedAudio = true,
                        startPlaying = audioUiSession.value?.playRequested == true)
                    audioUiSession.value = audioUiSession.value?.copy(localUri = offlineUri, loading = false, error = "")
                    android.util.Log.d("MobsterPlaybackMetrics", "surface=music offline_download_hit")
                } else {
                    // A deleted indexed file must not suppress online playback or downloads.
                    audioUiSession.value = audioUiSession.value?.copy(localUri = null, loading = true, error = "")
                    val result = if (warmed != null) warmed.payload
                    else if (MobsterMusicFeedApi.contentId(track.url) != null)
                        resolveRecoveredNative(track, session)
                    else JSONObject(PlaybackStreamResolver.resolve(
                        this@MobsterPlaybackService, track.url, "{}", forceRefresh = retry, audioOnly = true))
                    coroutineContext.ensureActive()
                    if (generation != audioGeneration ||
                    (MediaPlaybackCache.isAccountScoped(track.url) &&
                        session.sessionGeneration != MobsterSession.sessionGeneration.value)) return@launch
                    if ((MobsterMusicFeedApi.contentId(track.url) != null || MobsterCommunityMedia.isReference(track.url)) && session.feedOwner != MobsterSession.accountId.value) {
                        audioUiSession.value = audioUiSession.value?.copy(loading = false, error = "Account changed. Reopen Music.")
                        return@launch
                    }
                    if (!result.optBoolean("ok")) {
                        val code = result.optString("error_code", "unknown")
                        android.util.Log.w("MobsterPlaybackMetrics", "surface=music resolution_failed code=$code")
                        val message = MobsterAudioStream.failureMessage(code)
                        audioUiSession.value = audioUiSession.value?.copy(loading = false, error = message)
                        return@launch
                    }
                    result.put("title", track.title).put("artist", track.artist.ifBlank { track.uploader })
                        .put("thumbnail", track.thumbnail)
                    // A warmed or just-resolved CDN URL can expire before the
                    // first read. One fresh resolution is allowed for this selection.
                    if (!retry) refreshableAudioGeneration = generation
                    localBinder.playAudioResolved(result.toString(), session.playbackKey, managedAudio = true,
                        startPlaying = audioUiSession.value?.playRequested == true)
                }
                if (generation == audioGeneration)
                    audioUiSession.value = audioUiSession.value?.copy(loading = false, error = "")
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) {
                if (generation == audioGeneration)
                    audioUiSession.value = audioUiSession.value?.copy(loading = false, error = "Could not start audio playback.")
            } finally {
                if (generation == audioGeneration && warmHandoff != null) {
                    warmHandoff?.let { preloadManager.remove(it.source) }
                    warmHandoff = null
                    clearAudioWarmup()
                }
                if (generation == audioGeneration && activePlaybackKey == null) {
                    player.stop()
                    player.clearMediaItems()
                    releaseActiveWarmAudio()
                }
            }
        }
    }

    private fun localAudioUri(track: PlayerQueueItem): android.net.Uri? =
        android.net.Uri.parse(track.url).takeIf { it.scheme == "content" || it.scheme == "file" }

    private fun audioKey(track: PlayerQueueItem): String = localAudioUri(track)?.let {
        "local-media:" + it.toString().hashCode()
    } ?: track.url

    private fun switchAudio(session: AudioUiSession, timeline: MusicTimeline<PlayerQueueItem>,
                            forcePlay: Boolean = false) {
        if (timeline.current.id == session.timeline.current.id) return
        val track = timeline.current.track
        loadAudio(session.copy(playbackKey = audioKey(track), timeline = timeline, localUri = localAudioUri(track),
            recoveryPositionMs = 0L, playRequested = forcePlay ||
                if (activePlaybackKey == session.playbackKey) player.playWhenReady else session.playRequested),
            restartAtBeginning = true)
    }

    private fun updateAudioTimeline(transform: (MusicTimeline<PlayerQueueItem>) -> MusicTimeline<PlayerQueueItem>) {
        val session = audioUiSession.value ?: return
        val updated = transform(session.timeline)
        if (updated == session.timeline) return
        clearAudioWarmup()
        attemptedAudioGeneration = -1L
        val revised = session.copy(timeline = updated)
        audioUiSession.value = revised
        persistMusicQueue(revised)
    }

    private fun advanceAudio(completed: Boolean) {
        val session = audioUiSession.value ?: return
        if (completed && (!session.playRequested || session.loading || session.error.isNotBlank() ||
                !activeAudioOnly || activePlaybackKey != session.playbackKey)) return
        if (completed && (session.repeatMode == 1 ||
                    (session.repeatMode == 2 && session.queue.isEmpty() && session.history.isEmpty()))) {
            player.seekTo(0L)
            player.play()
        } else {
            switchAudio(session, session.timeline.next())
        }
    }

    inner class LocalBinder : Binder() {
        val player: ExoPlayer
            get() = this@MobsterPlaybackService.player
        internal val restrictedMediaOwner: StateFlow<Any?> get() = restrictedOwner

        internal fun beginRestrictedMedia(lease: Any): Boolean {
            if (destroying) return false
            shortsNativeOwnership.revoke()
            stopPlayback(preserveMusic = true, preserveVideoHandoff = true)
            restrictedOwner.value = lease
            mediaSession?.release()
            mediaSession = null
            player.volume = 1f
            player.setAudioAttributes(AudioAttributes.DEFAULT, true)
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, false).build()
            return true
        }

        internal fun endRestrictedMedia(lease: Any) {
            if (restrictedOwner.value !== lease) return
            restrictedOwner.value = null
            if (!destroying && activePlaybackKey == null && mediaSession == null) {
                player.pause()
                player.stop()
                player.clearMediaItems()
                if (restoreMusicQueue(allowSuspended = true)) ensureMediaSession()
            }
        }

        val currentPlaybackKey: String
            get() = activePlaybackKey.orEmpty()
        val isAudioOnlyPlayback: Boolean
            get() = activeAudioOnly
        internal val audioState: StateFlow<AudioUiSession?> get() = audioUiSession
        internal val sleepTimerDeadline: StateFlow<Long?> get() = musicSleepDeadline
        internal fun setSleepTimer(minutes: Int) = setMusicSleepTimer(minutes)
        internal fun clearSleepTimer() = cancelMusicSleepTimer()
        internal fun startAudio(track: PlayerQueueItem, queue: List<PlayerQueueItem>, local: android.net.Uri?, attach: Boolean) {
            if (MobsterPlaybackRouter.youtubeVideoId(track.url) != null) return
            val key = if (local != null) "local-media:" + local.toString().hashCode() else track.url
            if (attach && audioUiSession.value != null) {
                val active = audioUiSession.value ?: return
                if (MobsterMusicFeedApi.contentId(active.track.url) != null && active.feedOwner != MobsterSession.accountId.value) {
                    stopPlayback()
                    audioUiSession.value = active.copy(loading = false, error = "Account changed. Reopen Music.", timeline = MusicTimeline.start(active.track, emptyList()))
                } else if (active.playbackKey != key) {
                    // An old mini-player click must not replace the live queue.
                    return
                }
                return
            }
            // A repeated selection of the live track attaches to its current queue instead
            // of tearing down the service or discarding its playhead.
            val current = audioUiSession.value
            if (!attach && current?.playbackKey == key && current.feedOwner == MobsterSession.accountId.value &&
                current.sessionGeneration == MobsterSession.sessionGeneration.value && current.error.isBlank()) {
                if (!current.loading) resumeAudio()
                return
            }
            if (!attach && current == null) {
                val suspended = suspendedMusicQueue()
                if (suspended?.playbackKey == key) {
                    loadAudio(suspended.copy(playRequested = true))
                    return
                }
            }
            val session = AudioUiSession(key, MusicTimeline.start(track,
                queue.filter { (local == null || localAudioUri(it) != null) && MobsterPlaybackRouter.youtubeVideoId(it.url) == null }),
                localUri = local, feedOwner = MobsterSession.accountId.value)
            if (attach) {
                if (activeAudioOnly && activePlaybackKey == key && player.currentMediaItem != null)
                    audioUiSession.value = session.copy(loading = false)
                else audioUiSession.value = session.copy(loading = false, error = "The active track changed.")
            } else loadAudio(session)
        }
        internal fun pauseAudio() {
            audioUiSession.value = audioUiSession.value?.copy(playRequested = false)
            player.pause()
        }
        internal fun resumeAudio() {
            val session = audioUiSession.value ?: return
            musicYieldedToShorts.value = false
            shortsNativeOwnership.revoke()
            val revised = session.copy(playRequested = true)
            audioUiSession.value = revised
            if (session.loading) return
            if (session.error.isNotBlank() || activePlaybackKey != session.playbackKey || player.currentMediaItem == null) {
                loadAudio(revised, retry = true)
            } else {
                if (player.playbackState == Player.STATE_ENDED) player.seekTo(0L)
                player.play()
            }
        }
        internal fun toggleAudioPlayback() {
            val session = audioUiSession.value ?: return
            if (session.loading) return
            if (activePlaybackKey == session.playbackKey && player.playWhenReady && player.playbackState != Player.STATE_ENDED)
                pauseAudio()
            else resumeAudio()
        }
        internal fun nextAudio() = advanceAudio(false)
        internal fun previousAudio() {
            val session = audioUiSession.value ?: return
            if (activePlaybackKey == session.playbackKey && player.currentPosition > 3_000L) {
                player.seekTo(0L)
                return
            }
            val previous = session.timeline.previous()
            if (previous == session.timeline) {
                if (activePlaybackKey == session.playbackKey) player.seekTo(0L)
            } else switchAudio(session, previous)
        }
        internal fun selectAudioOccurrence(id: String) {
            val session = audioUiSession.value ?: return
            val upcoming = session.timeline.select(id)
            switchAudio(session, if (upcoming != session.timeline) upcoming else session.timeline.selectPast(id), forcePlay = true)
        }
        internal fun moveAudioOccurrence(id: String, target: Int) = updateAudioTimeline { it.move(id, target) }
        internal fun removeAudioOccurrence(id: String): MusicTimeline.Removed<PlayerQueueItem>? {
            val session = audioUiSession.value ?: return null
            val (updated, removed) = session.timeline.remove(id)
            if (removed != null) updateAudioTimeline { updated }
            return removed
        }
        internal fun undoAudioRemoval(removed: MusicTimeline.Removed<PlayerQueueItem>, expectedSession: String) {
            val session = audioUiSession.value ?: return
            if (session.timeline.sessionId != expectedSession) return
            updateAudioTimeline { it.undo(removed) }
        }
        internal fun retryAudio() { audioUiSession.value?.let { loadAudio(it, retry = true) } }
        internal fun toggleAudioShuffle() = updateAudioTimeline { it.toggleShuffle() }
        internal fun cycleAudioRepeat() = updateAudioTimeline { it.cycleRepeat() }

        // The active source, not its persisted restore descriptor, owns the identity.
        internal fun currentCatalogContext(): CatalogContentContext? = activeCatalogContext

        internal fun ownsVideo(pageUrl: String, contentContext: CatalogContentContext?): Boolean =
            matchesActiveVideoIdentity(pageUrl, contentContext, activePlaybackKey, activeCatalogContext,
                player.currentMediaItem?.mediaId, !destroying && !activeAudioOnly && restrictedOwner.value == null,
                MediaPlaybackCache.isAccountScoped(pageUrl), activeNativeSessionGeneration,
                MobsterSession.sessionGeneration.value)

        internal fun canAttachVideo(pageUrl: String, contentContext: CatalogContentContext?): Boolean =
            ownsVideo(pageUrl, contentContext) && player.playerError == null &&
                player.playbackState != Player.STATE_IDLE

        fun play(
            source: MediaSource,
            playbackKey: String,
            restoreDescriptor: String = "",
            mediaItem: MediaItem? = null,
            forceSourceReplacement: Boolean = false,
            startPositionMs: Long? = null,
            startPlaying: Boolean = true,
            resumeSavedPosition: Boolean = true,
            nativeSessionGeneration: Long? = null
        ) {
            val scopedGeneration = if (MediaPlaybackCache.isAccountScoped(playbackKey))
                requireNotNull(nativeSessionGeneration) else null
            check(scopedGeneration == null || scopedGeneration == MobsterSession.sessionGeneration.value) {
                "Playback account changed"
            }
            if (startPlaying) shortsNativeOwnership.revoke()
            restrictedOwner.value = null
            val wasAudioOnly = activeAudioOnly
            suspendMusicQueueForVideo()
            activeAudioOnly = false
            musicActive.value = false
            ensureMediaSession()
            restoreJob?.cancel()
            restoreJob = null
            val requestedMediaUri = mediaItem?.localConfiguration?.uri
            val currentMediaUri = player.currentMediaItem?.localConfiguration?.uri
            val descriptor = runCatching { JSONObject(restoreDescriptor) }.getOrNull()
            val requestedCatalogContext = CatalogContentContext.fromJson(descriptor?.optJSONObject("content_context"))
            if (!forceSourceReplacement && !wasAudioOnly && activePlaybackKey == playbackKey &&
                activeCatalogContext == requestedCatalogContext &&
                activeNativeSessionGeneration == scopedGeneration && player.playerError == null &&
                player.playbackState != Player.STATE_IDLE &&
                player.playbackState != Player.STATE_ENDED &&
                (requestedMediaUri == null || requestedMediaUri == currentMediaUri)
            ) return
            persistPlaybackPosition()
            // A new video cannot inherit a temporary hold rate from its predecessor.
            if (wasAudioOnly || activePlaybackKey != playbackKey || activeCatalogContext != requestedCatalogContext)
                player.setPlaybackSpeed(1f)
            activeOfflineProgressKey = null
            activePlaybackKey = playbackKey
            activeCatalogContext = requestedCatalogContext
            activeNativeSessionGeneration = scopedGeneration
            val state = preferences.edit().putString(KEY_ACTIVE_PLAYBACK_KEY, playbackKey)
            if (MobsterCommunityMedia.isReference(playbackKey)) {
                // A private native grant is not a restorable transport descriptor.
                state.putString(KEY_ACTIVE_PLAYBACK_DESCRIPTOR, encryptPlaybackDescriptor(JSONObject()
                    .put("page_url",playbackKey).toString()))
            } else if (restoreDescriptor.isNotBlank()) {
                state.putString(KEY_ACTIVE_PLAYBACK_DESCRIPTOR, encryptPlaybackDescriptor(restoreDescriptor))
            } else state.remove(KEY_ACTIVE_PLAYBACK_DESCRIPTOR)
            state.putBoolean(KEY_PLAY_WHEN_READY, startPlaying).apply()
            val fingerprint = descriptor?.let(::mobsterTransportFingerprint)
            val nowMs = SystemClock.elapsedRealtime()
            val expiryMs = nowMs + (descriptor?.let {
                PlaybackStreamResolver.cacheTtlMs(it, System.currentTimeMillis())
            } ?: 0L)
            val managedSource = mediaItem?.let { item ->
                val existing = preloadedHomeSources[item.mediaId]
                if (existing == null || existing.item != item ||
                    existing.sessionGeneration != scopedGeneration ||
                    !mobsterCanReusePreload(existing.transportFingerprint, fingerprint,
                        existing.expiresAtMs, nowMs, forceSourceReplacement)) {
                    // A retry can resolve the same page to a refreshed signed
                    // media URL. Replace the old preload entry instead of handing
                    // the player a stale source registered under the same page key.
                    existing?.let { preloadManager.remove(it.source) }
                    val ranking = homePreloadPolicy.currentIndex.takeIf { it != C.INDEX_UNSET } ?: 0
                    preloadManager.add(source, ranking)
                    preloadedHomeSources[item.mediaId] = HomeRegisteredSource(item, source, ranking,
                        fingerprint, expiryMs, scopedGeneration)
                    preloadManager.invalidate()
                }
                preloadManager.getMediaSource(item)
            }
            android.util.Log.d(
                "MobsterPlaybackMetrics",
                "surface=home source_handoff_preloaded=" + (managedSource != null) +
                    " media_id_hash=" +
                    (mediaItem?.mediaId ?: playbackKey).hashCode().toUInt().toString(16)
            )
            // Reset subtitle auto-selection for every new media item. A manual
            // language choice on the previous video must not leak into this one.
            mediaItem?.localConfiguration?.subtitleConfigurations?.let { subtitleTracks ->
                val defaultSubtitle = subtitleTracks.firstOrNull {
                    it.selectionFlags and C.SELECTION_FLAG_DEFAULT != 0
                }
                val textSelection = player.trackSelectionParameters.buildUpon()
                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, defaultSubtitle == null)
                defaultSubtitle?.language?.takeIf { it.isNotBlank() }?.let {
                    textSelection.setPreferredTextLanguage(it)
                }
                player.trackSelectionParameters = textSelection.build()
            }
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, false)
                .build()
            player.setAudioAttributes(AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(), true)
            // Never briefly resume the outgoing paused media while swapping sources.
            player.playWhenReady = false
            player.setMediaSource(managedSource ?: source)
            releaseActiveWarmAudio()
            mediaItem?.let { item ->
                val index = preloadedHomeSources[item.mediaId]?.index
                    ?: homePreloadPolicy.currentIndex.takeIf { it != C.INDEX_UNSET } ?: 0
                homePreloadPolicy.currentIndex = index
                preloadManager.setCurrentPlayingIndex(index)
            }
            trimHomeSources()
            preloadManager.invalidate()
            val targetPosition = startPositionMs ?: if (resumeSavedPosition)
                savedVideoPosition(playbackKey, requestedCatalogContext) else null
            targetPosition?.let { player.seekTo(it.coerceAtLeast(0L)) }
            prepareStartedAtMs = SystemClock.elapsedRealtime()
            android.util.Log.i(
                "MobsterPlaybackMetrics",
                "stage=prepare_start surface=home playback_key_hash=" +
                    playbackKey.hashCode().toUInt().toString(16)
            )
            player.playWhenReady = startPlaying
            player.prepare()
        }

        fun playAudioResolved(payload: String, playbackKey: String, managedAudio: Boolean = false,
                              startPlaying: Boolean = true) {
            val resolved = JSONObject(payload)
            val scopedGeneration = if (MediaPlaybackCache.isAccountScoped(playbackKey))
                resolved.getLong("native_session_generation") else null
            check(scopedGeneration == null || scopedGeneration == MobsterSession.sessionGeneration.value) {
                "Playback account changed"
            }
            if (startPlaying) shortsNativeOwnership.revoke()
            restrictedOwner.value = null
            if (!managedAudio) cancelAudioQueue()
            musicActive.value = true
            ensureMediaSession()
            if (activeAudioOnly && activePlaybackKey == playbackKey &&
                activeNativeSessionGeneration == scopedGeneration && player.playerError == null &&
                player.playbackState != Player.STATE_IDLE &&
                player.playbackState != Player.STATE_ENDED
            ) {
                activeAudioOnly = true
                player.playWhenReady = startPlaying
                return
            }
            activeAudioOnly = true
            restoreJob?.cancel()
            restoreJob = null
            persistPlaybackPosition()
            activeOfflineProgressKey = null
            MobsterAudioStream.normalize(resolved)
            // Use a separately resolved audio rendition instead of merging and
            // downloading a video track which the user never watches.
            val audioUrl = resolved.optString("audio_url")
            val pending = warmHandoff?.takeIf { managedAudio && it.key == playbackKey }
            warmHandoff = null
            val managed = pending?.let { preloadManager.getMediaSource(it.item) }
            if (pending != null && managed == null) preloadManager.remove(pending.source)
            val source = managed ?: if (audioUrl.startsWith("https://") || audioUrl.startsWith("http://")) {
                val map = resolvedAudioHeaders(resolved)
                val audioItem = MobsterAudioStream.mediaItem(resolved, playbackKey)
                if (MobsterMusicFeedApi.contentId(playbackKey) != null || MobsterCommunityMedia.isReference(playbackKey)) {
                    // Account-scoped grants must not populate the public disk cache.
                    MediaPlaybackCache.accountScopedSourceFactory(this@MobsterPlaybackService, map,
                        sessionGeneration = requireNotNull(scopedGeneration))
                        .createMediaSource(audioItem)
                } else MediaPlaybackCache.publicAudioSourceFactory(this@MobsterPlaybackService, map)
                    .createMediaSource(audioItem)
            } else createResolvedMediaSource(resolved)
            preloadedHomeSources.values.forEach { preloadManager.remove(it.source) }
            preloadedHomeSources.clear()
            homePreloadPolicy.currentIndex = C.INDEX_UNSET
            if (pending == null) preloadManager.invalidate()
            activePlaybackKey = playbackKey
            activeCatalogContext = null
            activeNativeSessionGeneration = scopedGeneration
            preferences.edit()
                .putString(KEY_ACTIVE_PLAYBACK_KEY, playbackKey)
                .remove(KEY_ACTIVE_PLAYBACK_DESCRIPTOR)
                .putBoolean(KEY_PLAY_WHEN_READY, startPlaying)
                .apply()
            player.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(C.USAGE_MEDIA)
                    .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
                    .build(),
                true
            )
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, true)
                .build()
            player.setMediaSource(source)
            releaseActiveWarmAudio()
            activeWarmAudio = pending?.takeIf { managed != null }
            homePreloadPolicy.audioWarmRank = C.INDEX_UNSET
            preloadManager.invalidate()
            if (pending != null) android.util.Log.d("MobsterPlaybackMetrics", "surface=music next_audio_handoff=${managed != null}")
            val saved = preferences.getLong(positionKey(playbackKey), 0L)
            if (saved > 0L) player.seekTo(saved)
            player.prepare()
            player.playWhenReady = startPlaying
        }

        fun preloadResolved(pageUrl: String, title: String, payload: String, index: Int) {
            registerHomePreload(pageUrl, title, payload, index)
        }

        fun resetHomePreloads() {
            resetHomePreloadWindow()
        }

        fun pause() = player.pause()
        fun resume() {
            shortsNativeOwnership.revoke()
            player.play()
        }
        /**
         * Routes downloaded/local media through the same long-lived player used
         * for streamed media. Activities only attach a PlayerView; they never
         * create or release their own ExoPlayer instances.
         */
        fun playLocalMedia(
            uri: android.net.Uri,
            title: String,
            playbackKey: String,
            audioOnly: Boolean = false,
            managedAudio: Boolean = false,
            startPositionMs: Long? = null,
            startPlaying: Boolean = true,
            offlineProgressKey: String? = null
        ) {
            restrictedOwner.value = null
            if (!audioOnly) suspendMusicQueueForVideo()
            else if (!managedAudio) cancelAudioQueue()
            val wasAudioOnly = activeAudioOnly
            val scopedGeneration = if (MediaPlaybackCache.isAccountScoped(playbackKey))
                audioUiSession.value?.sessionGeneration ?: MobsterSession.sessionGeneration.value else null
            check(scopedGeneration == null || scopedGeneration == MobsterSession.sessionGeneration.value) {
                "Playback account changed"
            }
            require(uri.scheme.equals("content", true) || uri.scheme.equals("file", true)) {
                "Local media URI must use content:// or file://"
            }
            restoreJob?.cancel()
            restoreJob = null
            require(offlineProgressKey == null ||
                (!audioOnly && uri.scheme == "content" && offlineProgressKey.matches(Regex("p_[a-f0-9]{64}"))))
            if (startPlaying) shortsNativeOwnership.revoke()
            val currentUri = player.currentMediaItem?.localConfiguration?.uri
            if (activeOfflineProgressKey == offlineProgressKey && wasAudioOnly == audioOnly && activePlaybackKey == playbackKey && currentUri == uri &&
                activeNativeSessionGeneration == scopedGeneration && player.playerError == null && player.playbackState != Player.STATE_IDLE &&
                player.playbackState != Player.STATE_ENDED
            ) {
                player.playWhenReady = startPlaying
                return
            }

            persistPlaybackPosition()
            if (!audioOnly && (wasAudioOnly || activePlaybackKey != playbackKey)) player.setPlaybackSpeed(1f)
            activeOfflineProgressKey = null
            activeAudioOnly = audioOnly
            musicActive.value = audioOnly
            ensureMediaSession()
            preloadedHomeSources.values.forEach { preloadManager.remove(it.source) }
            preloadedHomeSources.clear()
            homePreloadPolicy.currentIndex = C.INDEX_UNSET
            preloadManager.invalidate()
            activePlaybackKey = playbackKey
            activeCatalogContext = null
            activeNativeSessionGeneration = scopedGeneration
            preferences.edit()
                .putString(KEY_ACTIVE_PLAYBACK_KEY, playbackKey)
                .remove(KEY_ACTIVE_PLAYBACK_DESCRIPTOR)
                .putBoolean(KEY_PLAY_WHEN_READY, startPlaying)
                .apply()
            player.setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(C.USAGE_MEDIA)
                    .setContentType(if (audioOnly) C.AUDIO_CONTENT_TYPE_MUSIC else C.AUDIO_CONTENT_TYPE_MOVIE)
                    .build(),
                true
            )
            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                .setTrackTypeDisabled(C.TRACK_TYPE_VIDEO, audioOnly)
                .build()
            val item = MediaItem.Builder()
                .setMediaId(playbackKey)
                .setUri(uri)
                .setMediaMetadata(
                    androidx.media3.common.MediaMetadata.Builder()
                        .setTitle(title.ifBlank { "Downloaded media" })
                        .build()
                )
                .build()
            player.playWhenReady = false
            player.setMediaItem(item)
            releaseActiveWarmAudio()
            val saved = startPositionMs ?: if (offlineProgressKey != null)
                LocalPlaybackProgressStore.get(this@MobsterPlaybackService, offlineProgressKey)?.resumePositionMs() ?: 0L
            else preferences.getLong(positionKey(playbackKey), 0L)
            if (saved > 0L || startPositionMs != null || offlineProgressKey != null) player.seekTo(saved.coerceAtLeast(0L))
            // Install scope only after assigning and seeking the new source. Callback checkpointing
            // from the old item must not write the outgoing playhead under the incoming occurrence.
            activeOfflineProgressKey = offlineProgressKey
            player.playWhenReady = startPlaying
            player.prepare()
        }
        fun stopPlayback(preserveMusic: Boolean = false, restoreSuspendedMusic: Boolean = false,
                         preserveVideoHandoff: Boolean = false) {
            restrictedOwner.value = null
            if (preserveVideoHandoff) MobsterVideoHandoff.retainNativeForDomainSwitch()
            else MobsterVideoHandoff.clearNative()
            recordMusicListening(force = true)
            player.pause()
            if (preserveMusic) suspendMusicQueueForVideo() else cancelAudioQueue()
            // Capture the live playhead before stop()/clearMediaItems() reset it.
            // This checkpoint is required when Home is genuinely dismissed.
            persistPlaybackPosition()
            activeOfflineProgressKey = null
            restoreJob?.cancel()
            restoreJob = null
            player.stop()
            player.clearMediaItems()
            releaseActiveWarmAudio()
            preloadedHomeSources.values.forEach { preloadManager.remove(it.source) }
            preloadedHomeSources.clear()
            homePreloadPolicy.currentIndex = C.INDEX_UNSET
            preloadManager.invalidate()
            activePlaybackKey = null
            activeCatalogContext = null
            activeNativeSessionGeneration = null
            activeAudioOnly = false
            musicActive.value = false
            preferences.edit().remove(KEY_ACTIVE_PLAYBACK_KEY)
                .remove(KEY_ACTIVE_PLAYBACK_DESCRIPTOR).remove(KEY_PLAY_WHEN_READY).apply()
            if (preserveMusic && restoreSuspendedMusic && restoreMusicQueue(allowSuspended = true)) {
                ensureMediaSession()
            } else stopSelf()
        }
    }

    override fun onCreate() {
        super.onCreate()
        runningInstance = this
        restoreScope.launch {
            MobsterInstantPlaybackEngine.observeTuning(this@MobsterPlaybackService).collect { updated ->
                val previous = currentPlaybackTuning()
                adaptiveTuning = updated
                if (updated != previous && ::preloadManager.isInitialized) {
                    homePreloadPolicy.tuning = updated
                    adaptiveQualityController?.refreshPolicy()
                    trimHomeSources()
                    preloadManager.invalidate()
                    android.util.Log.i(
                        "MobsterPlaybackMetrics",
                        "surface=home preload_policy_updated depth=${updated.preloadDepth}"
                    )
                }
            }
        }
        val activeTuning = currentPlaybackTuning()
        homePreloadPolicy.tuning = activeTuning
        android.util.Log.i(
            "MobsterPlaybackMetrics",
            "engine=instant surface=home preload_depth=${activeTuning.preloadDepth} " +
                "fast_network=${activeTuning.fastNetwork} " +
                "buffer_ms=${activeTuning.minBufferMs}/${activeTuning.maxBufferMs}"
        )
        // The same mutable load-control policy is shared by the Home player and
        // preload manager, so buffer limits can adapt without rebuilding playback.
        dynamicLoadControl = MobsterDynamicLoadControl(
            activeTuning.minBufferMs,
            activeTuning.maxBufferMs,
            activeTuning.playbackBufferMs,
            activeTuning.rebufferMs,
            if (activeTuning.preloadDepth >= 2) 16 * 1024 * 1024 else 10 * 1024 * 1024
        )
        val renderersFactory = DefaultRenderersFactory(this)
            .setEnableDecoderFallback(true)
            .setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_PREFER)
        val preloadBuilder = DefaultPreloadManager.Builder(this, homePreloadPolicy)
            .setLoadControl(dynamicLoadControl)
            .setRenderersFactory(renderersFactory)
        preloadManager = preloadBuilder.build()
        val playerBuilder = ExoPlayer.Builder(this, renderersFactory)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(C.USAGE_MEDIA)
                    .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
                    .build(),
                true
            )
            .setHandleAudioBecomingNoisy(true)
        player = preloadBuilder.buildExoPlayer(playerBuilder)
        adaptiveQualityController = MobsterAdaptiveQualityController(this, player, "home", dynamicLoadControl)
        // Prefer broadly hardware-supported AVC when an adaptive manifest offers
        // multiple codecs. This is a preference, not a claim that every device's
        // VP9 decoder is broken; decoder fallback remains enabled above.
        player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
            .setPreferredVideoMimeType(MimeTypes.VIDEO_H264)
            .build()
        preloadManager.addListener(object : PreloadManagerListener {
            override fun onCompleted(mediaItem: MediaItem) {
                android.util.Log.d(
                    "MobsterPlaybackMetrics",
                    "surface=home preload_completed media_id_hash=" +
                        mediaItem.mediaId.hashCode().toUInt().toString(16)
                )
            }
            override fun onError(exception: androidx.media3.exoplayer.source.preload.PreloadException) {
                // Preload exception messages can embed signed media URLs. Keep
                // diagnostics to the exception type, never its message/stack.
                android.util.Log.w(
                    "MobsterPlaybackMetrics",
                    "surface=home preload_error type=${exception.javaClass.simpleName}"
                )
            }
        })
        val savedSpeed = preferences.getFloat("playback_speed", 1f).coerceIn(0.25f, 3f)
        player.setPlaybackSpeed(savedSpeed)
        mediaSession = MediaSession.Builder(this, player).build()
        player.addListener(object : Player.Listener {
            override fun onPositionDiscontinuity(oldPosition:Player.PositionInfo,newPosition:Player.PositionInfo,reason:Int) {
                musicEvidence.discontinuity()
            }
            override fun onIsPlayingChanged(isPlayingNow: Boolean) {
                recordMusicListening(force = !isPlayingNow)
                if (isPlayingNow) {
                    metricPlayedKey = activePlaybackKey
                    if (activeAudioOnly && audioStartupKey == activePlaybackKey && audioStartupStarted > 0L) {
                        MobsterFeedMetrics.elapsed(MobsterFeedMetrics.Surface.MUSIC, MobsterFeedMetrics.Metric.AUDIO_START_MS, audioStartupStarted)
                        audioStartupStarted = 0L
                        audioStartupKey = null
                    }
                }
                isPlaying = isPlayingNow
                persistPlaybackPosition()
            }
            override fun onPlaybackStateChanged(playbackState: Int) {
                val surface = if (activeAudioOnly) MobsterFeedMetrics.Surface.MUSIC else MobsterFeedMetrics.Surface.HOME
                if (playbackState == Player.STATE_BUFFERING && metricPlayedKey != null &&
                    metricPlayedKey == activePlaybackKey && player.playWhenReady && metricBufferStarted == 0L) {
                    metricBufferStarted = MobsterFeedMetrics.now()
                } else if (playbackState == Player.STATE_READY && metricBufferStarted > 0L) {
                    if (metricPlayedKey == activePlaybackKey)
                        MobsterFeedMetrics.elapsed(surface, MobsterFeedMetrics.Metric.REBUFFER_MS, metricBufferStarted)
                    metricBufferStarted = 0L
                } else if (playbackState == Player.STATE_IDLE || playbackState == Player.STATE_ENDED) {
                    metricBufferStarted = 0L
                    metricPlayedKey = null
                }
                if (playbackState == Player.STATE_BUFFERING && bufferingStartedAtMs == 0L) {
                    bufferingStartedAtMs = SystemClock.elapsedRealtime()
                } else if (playbackState == Player.STATE_READY && bufferingStartedAtMs > 0L) {
                    val elapsed = SystemClock.elapsedRealtime() - bufferingStartedAtMs
                    totalBufferingMs += elapsed
                    bufferingEventCount += 1
                    android.util.Log.d(
                        "MobsterPlaybackMetrics",
                        "surface=home rebuffer_ms=$elapsed events=$bufferingEventCount total_ms=$totalBufferingMs"
                    )
                    bufferingStartedAtMs = 0L
                }
                if (playbackState == Player.STATE_ENDED) {
                    persistPlaybackPosition()
                    // Schedule queue advancement outside the player callback.
                    preferences.edit().remove(KEY_ACTIVE_PLAYBACK_KEY)
                        .remove(KEY_ACTIVE_PLAYBACK_DESCRIPTOR).remove(KEY_PLAY_WHEN_READY).apply()
                    val finishedKey = activePlaybackKey
                    recordMusicListening(force = true)
                    if (activeAudioOnly && finishedKey != null && musicSignalKey==finishedKey &&
                        audioUiSession.value?.playbackKey==finishedKey && musicSignalOwner==MobsterSession.accountId.value &&
                        player.currentMediaItem?.mediaId==finishedKey && musicEvidence.takeCompletion(player.duration))
                        sendMusicEvent(finishedKey, "watch_complete", owner = musicSignalOwner)
                    val generation = audioGeneration
                    progressHandler.post {
                        if (!destroying && generation == audioGeneration && activePlaybackKey == finishedKey &&
                            player.playbackState == Player.STATE_ENDED) advanceAudio(true)
                    }
                } else {
                    persistPlaybackPosition()
                }
            }
            override fun onRenderedFirstFrame() {
                val startedAt = prepareStartedAtMs
                if (startedAt > 0L) {
                    if (!activeAudioOnly) MobsterFeedMetrics.elapsed(MobsterFeedMetrics.Surface.HOME,
                        MobsterFeedMetrics.Metric.VIDEO_FIRST_FRAME_MS, startedAt)
                    android.util.Log.i(
                        "MobsterPlaybackMetrics",
                        "surface=home prepare_to_first_frame_ms=${SystemClock.elapsedRealtime() - startedAt}"
                    )
                    prepareStartedAtMs = 0L
                }
            }
            override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                MobsterFeedMetrics.record(if (activeAudioOnly) MobsterFeedMetrics.Surface.MUSIC else MobsterFeedMetrics.Surface.HOME,
                    MobsterFeedMetrics.Metric.PLAYBACK_ERROR, 1)
                audioStartupStarted = 0L
                audioStartupKey = null
                android.util.Log.w(
                    "MobsterPlaybackMetrics",
                    "surface=full player_error=${error.errorCodeName}"
                )
                val session = audioUiSession.value ?: return
                if (!activeAudioOnly || activePlaybackKey != session.playbackKey ||
                    session.loading || session.localUri != null) return
                val generation = audioGeneration
                if (refreshableAudioGeneration == generation && MobsterAudioStream.shouldRefresh(error)) {
                    refreshableAudioGeneration = -1L
                    // Wait for Media3 to finish transitioning to IDLE. A new user
                    // selection, owner change or stop must win over this callback.
                    progressHandler.post {
                        if (destroying) return@post
                        val current = audioUiSession.value ?: return@post
                        if (audioGeneration == generation && activeAudioOnly &&
                            activePlaybackKey == current.playbackKey && current.playbackKey == session.playbackKey &&
                            current.feedOwner == MobsterSession.accountId.value && player.playerError === error) {
                            loadAudio(current, retry = true)
                        }
                    }
                } else {
                    audioUiSession.value = session.copy(error = "The stream stopped. Retry or skip this track.")
                }
            }
            override fun onMediaItemTransition(mediaItem: androidx.media3.common.MediaItem?, reason: Int) {
                persistPlaybackPosition()
            }
        })
        if (!restoreMusicQueue()) restoreLastPlayback()
        restoreScope.launch {
            audioUiSession.collect { musicSessionPlayer?.refreshTimeline() }
        }
        restoreScope.launch {
            MobsterInstantPlaybackEngine.speculativePauseUntil.collect { deadline ->
                if (deadline <= SystemClock.elapsedRealtime() || destroying) return@collect
                // Only speculative resources: keep the current source, playback,
                // queue, and any source already committed to an audio handoff.
                if (warmAudio != null || audioWarmJob?.isActive == true) attemptedAudioGeneration = -1L
                clearAudioWarmup(preserveHandoff = warmHandoff != null)
                resetHomePreloadWindow()
            }
        }
        val initialSessionGeneration = MobsterSession.sessionGeneration.value
        restoreScope.launch {
            var observedGeneration = initialSessionGeneration
            MobsterSession.sessionGeneration.collect { generation ->
                if (generation == observedGeneration) return@collect
                observedGeneration = generation
                clearMusicCheckpoint()
                val session = audioUiSession.value
                val hasNativeQueue = session != null &&
                    (MediaPlaybackCache.isAccountScoped(session.track.url) ||
                        session.queue.any { MediaPlaybackCache.isAccountScoped(it.url) } ||
                        session.history.any { MediaPlaybackCache.isAccountScoped(it.url) })
                if (restrictedOwner.value != null ||
                    (hasNativeQueue && session?.sessionGeneration != generation) ||
                    (activePlaybackKey?.let(MediaPlaybackCache::isAccountScoped) == true &&
                        activeNativeSessionGeneration != generation)) {
                    localBinder.stopPlayback()
                } else {
                    // Preserve active public playback; discard only native speculative sources.
                    val iterator = preloadedHomeSources.entries.iterator()
                    while (iterator.hasNext()) {
                        val entry = iterator.next()
                        if (MediaPlaybackCache.isAccountScoped(entry.key) && entry.value.sessionGeneration != generation) {
                            preloadManager.remove(entry.value.source)
                            iterator.remove()
                        }
                    }
                    clearAudioWarmup()
                    preloadManager.invalidate()
                    MobsterVideoHandoff.clearNative()
                }
            }
        }
        progressHandler.post(checkpoint)
    }

    private fun restoreLastPlayback() {
        val key = preferences.getString(KEY_ACTIVE_PLAYBACK_KEY, null) ?: return
        val storedDescriptor = preferences.getString(KEY_ACTIVE_PLAYBACK_DESCRIPTOR, null) ?: return
        val descriptor = runCatching { decryptPlaybackDescriptor(storedDescriptor) }.getOrElse {
            android.util.Log.w("MobsterPlayback", "Saved playback credentials could not be decrypted type=${it.javaClass.simpleName}")
            clearSavedPlayback()
            return
        }
        if (!storedDescriptor.startsWith("v1:")) {
            runCatching {
                preferences.edit().putString(
                    KEY_ACTIVE_PLAYBACK_DESCRIPTOR, encryptPlaybackDescriptor(descriptor)
                ).apply()
            }.onFailure {
                android.util.Log.w("MobsterPlayback", "Unable to secure legacy playback descriptor type=${it.javaClass.simpleName}")
            }
        }
        // A process restart must never resume video in the background.
        val wasPlaying = false
        preferences.edit().putBoolean(KEY_PLAY_WHEN_READY, false).apply()
        val json = runCatching { JSONObject(descriptor) }.getOrElse {
            clearSavedPlayback()
            return
        }
        val pageUrl = json.optString("page_url")
        val contentContext = CatalogContentContext.fromJson(json.optJSONObject("content_context"))
        val savedPosition = savedVideoPosition(key, contentContext)
        if (MobsterCommunityMedia.isReference(pageUrl)) {
            // Account-bound published media must be reopened through its normal
            // authorized route, not through a stored transport grant.
            clearSavedPlayback()
            return
        }
        if (pageUrl.startsWith("https://") || pageUrl.startsWith("http://")) {
            val restorationOwner = MobsterFeedOwner.capture()
            // CDN URLs are commonly signed and short-lived. Re-extract from the
            // original page after process death instead of blindly replaying them.
            restoreJob = restoreScope.launch {
                try {
                    val resolverHeaders = buildMap {
                        put("Referer", pageUrl)
                        put("User-Agent", android.webkit.WebSettings.getDefaultUserAgent(this@MobsterPlaybackService))
                    }
                    val raw = PlaybackStreamResolver.resolve(
                        this@MobsterPlaybackService,
                        pageUrl,
                        JSONObject(resolverHeaders).toString(),
                        forceRefresh = true,
                        contentContext = contentContext
                    )
                    val fresh = JSONObject(raw)
                    require(fresh.optBoolean("ok")) {
                        fresh.optString("error", "The source could not provide a fresh stream.")
                    }
                    kotlinx.coroutines.currentCoroutineContext().ensureActive()
                    if (!restorationOwner.matchesCurrent() ||
                        preferences.getString(KEY_ACTIVE_PLAYBACK_KEY, null) != key ||
                        activePlaybackKey != null) return@launch
                    val source = createResolvedMediaSource(fresh, createResolvedMediaItem(fresh, mediaId = key))
                    val freshDescriptor = JSONObject()
                        .put("page_url", pageUrl)
                        .put("content_context", contentContext?.toJson())
                        .put("stream_url", fresh.optString("url"))
                        .put("headers", fresh.optJSONObject("http_headers") ?: JSONObject())
                    if (fresh.optString("video_url").isNotBlank() && fresh.optString("audio_url").isNotBlank()) {
                        freshDescriptor.put("video_url", fresh.optString("video_url"))
                            .put("audio_url", fresh.optString("audio_url"))
                            .put("video_headers", fresh.optJSONObject("video_headers") ?: JSONObject())
                            .put("audio_headers", fresh.optJSONObject("audio_headers") ?: JSONObject())
                    }
                    preferences.edit().putString(
                        KEY_ACTIVE_PLAYBACK_DESCRIPTOR, encryptPlaybackDescriptor(freshDescriptor.toString())
                    ).apply()
                    player.playWhenReady = false
                    activePlaybackKey = key
                    activeCatalogContext = contentContext
                    player.setMediaSource(source)
                    if (!fresh.optBoolean("is_live") &&
                        !fresh.optString("live_status").equals("is_live", true)) player.seekTo(savedPosition)
                    player.prepare()
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    android.util.Log.w("MobsterPlayback", "Fresh playback restoration failed type=${error.javaClass.simpleName}")
                    // Keep the encrypted source-page descriptor so a later user
                    // retry can resolve again; don't discard recoverable history.
                    if (activePlaybackKey == null && !ownsMusic()) player.stop()
                }
            }
            return
        }
        // Backward compatibility for descriptors written before source-page
        // restoration was introduced.
        runCatching {
            val source = createResolvedMediaSource(json, createResolvedMediaItem(json, mediaId = key))
            activePlaybackKey = key
            activeCatalogContext = contentContext
            player.setMediaSource(source)
            player.seekTo(savedPosition)
            player.prepare()
            player.playWhenReady = wasPlaying
        }.onFailure {
            android.util.Log.w("MobsterPlayback", "Unable to restore previous playback source type=${it.javaClass.simpleName}")
            clearSavedPlayback()
        }
    }

    @OptIn(UnstableApi::class)
    private fun createResolvedMediaItem(
        json: JSONObject,
        title: String = json.optString("title", "Video"),
        mediaId: String = json.optString("page_url")
    ): MediaItem {
        val videoUrl = json.optString("video_url")
        val url = videoUrl.ifBlank { json.optString("url").ifBlank { json.optString("stream_url") } }
        require(url.startsWith("https://") || url.startsWith("http://")) {
            "Resolved playback URL is invalid"
        }
        val subtitles = buildList {
            val nativeTrack = MobsterNativeCaption.configuration(json, mediaId)
            nativeTrack?.let { add(it) }
            var defaultTrackAssigned = nativeTrack != null
            val tracks = json.optJSONArray("subtitles") ?: return@buildList
            for (index in 0 until tracks.length()) {
                val track = tracks.optJSONObject(index) ?: continue
                val trackUrl = track.optString("url")
                val language = track.optString("language")
                val mime = when (track.optString("ext").lowercase()) {
                    "vtt" -> MimeTypes.TEXT_VTT
                    "srt" -> MimeTypes.APPLICATION_SUBRIP
                    "ttml" -> MimeTypes.APPLICATION_TTML
                    "ass", "ssa" -> MimeTypes.TEXT_SSA
                    else -> null
                }
                if ((trackUrl.startsWith("https://") || trackUrl.startsWith("http://")) && mime != null) {
                    val configuration = MediaItem.SubtitleConfiguration.Builder(android.net.Uri.parse(trackUrl))
                        .setMimeType(mime)
                        .setLanguage(language)
                        .setLabel(track.optString("name").ifBlank { language })
                        .setRoleFlags(C.ROLE_FLAG_SUBTITLE)
                    if (track.optBoolean("is_default", false) && !defaultTrackAssigned) {
                        configuration.setSelectionFlags(C.SELECTION_FLAG_DEFAULT)
                        defaultTrackAssigned = true
                    }
                    add(configuration.build())
                }
            }
        }
        return MediaItem.Builder()
            .setMediaId(mediaId.ifBlank { url })
            .setUri(url)
            .setMimeType(MobsterInstantPlaybackEngine.inferMimeType(url, json.optString("mime_type")))
            .setMediaMetadata(
                androidx.media3.common.MediaMetadata.Builder()
                    .setTitle(title).setDisplayTitle(title).build()
            )
            .setSubtitleConfigurations(subtitles)
            .build()
    }

    /**
     * Drop stale entries when Home starts a fresh query/refresh. Keep the
     * currently playing managed source attached; removing it mid-playback can
     * interrupt the active player. All other entries belong to the old feed.
     */
    private fun resetHomePreloadWindow() {
        if (!::preloadManager.isInitialized || activeAudioOnly) return
        intentCurrentIndex = C.INDEX_UNSET
        val iterator = preloadedHomeSources.entries.iterator()
        while (iterator.hasNext()) {
            val entry = iterator.next()
            if (entry.key != activePlaybackKey) {
                preloadManager.remove(entry.value.source)
                iterator.remove()
            }
        }
        val activeIndex = activePlaybackKey?.let { preloadedHomeSources[it]?.index }
        homePreloadPolicy.currentIndex = activeIndex ?: C.INDEX_UNSET
        if (activeIndex != null) preloadManager.setCurrentPlayingIndex(activeIndex)
        preloadManager.invalidate()
        android.util.Log.d(
            "MobsterPlaybackMetrics",
            "surface=home preload_window_reset retained_active=" + (activeIndex != null) +
                " count=" + preloadedHomeSources.size
        )
    }

    // Called after active source attachment, never while evicting the outgoing
    // player source before the handoff has been committed.
    private fun trimHomeSources() {
        val evictions = playbackSourceEvictions(
            preloadedHomeSources.mapValues { it.value.index }, activePlaybackKey,
            homePreloadPolicy.currentIndex.takeUnless { it == C.INDEX_UNSET },
            currentPlaybackTuning().preloadDepth
        )
        evictions.forEach { key ->
            preloadedHomeSources.remove(key)?.let { preloadManager.remove(it.source) }
        }
    }

    private fun registerHomePreload(pageUrl: String, title: String, payload: String, index: Int) {
        if (!::preloadManager.isInitialized || activeAudioOnly || index < 0 || destroying ||
            MobsterInstantPlaybackEngine.speculationPaused()) return
        try {
            val json = JSONObject(payload)
            if (!json.optBoolean("ok")) return
            val scopedGeneration = if (MediaPlaybackCache.isAccountScoped(pageUrl))
                json.optLong("native_session_generation", -1L) else null
            if (scopedGeneration != null && scopedGeneration != MobsterSession.sessionGeneration.value) return
            val ttlMs = PlaybackStreamResolver.cacheTtlMs(json, System.currentTimeMillis())
            val fingerprint = mobsterTransportFingerprint(json) ?: return
            if (ttlMs <= 0L) return
            val nowMs = SystemClock.elapsedRealtime()
            // Never replace a source currently attached to the shared player
            // merely because a speculative resolution finished late.
            if (pageUrl == activePlaybackKey) return
            json.put("page_url", pageUrl)
            json.put("title", title)
            val item = createResolvedMediaItem(json, title, pageUrl)
            homePreloadPolicy.currentIndex = intentCurrentIndex.takeIf { it != C.INDEX_UNSET } ?: index
            preloadedHomeSources[pageUrl]?.let { existing ->
                if (existing.item == item && existing.index == index &&
                    existing.sessionGeneration == scopedGeneration && mobsterCanReusePreload(existing.transportFingerprint, fingerprint,
                        existing.expiresAtMs, nowMs, false)) {
                    preloadManager.setCurrentPlayingIndex(homePreloadPolicy.currentIndex)
                    preloadManager.invalidate()
                    return
                }
                preloadManager.remove(existing.source)
                preloadedHomeSources.remove(pageUrl)
            }
            val mediaSourceBuildStartedAtMs = SystemClock.elapsedRealtime()
            val source = createResolvedMediaSource(json, item)
            android.util.Log.d(
                "MobsterPlaybackMetrics",
                "stage=media_source_built surface=home mode=preload " +
                    "media_source_build_ms=${SystemClock.elapsedRealtime() - mediaSourceBuildStartedAtMs}"
            )
            preloadedHomeSources[pageUrl] = HomeRegisteredSource(item, source, index,
                fingerprint, nowMs + ttlMs, scopedGeneration)
            preloadManager.add(source, index)
            preloadManager.setCurrentPlayingIndex(homePreloadPolicy.currentIndex)
            trimHomeSources()
            preloadManager.invalidate()
            android.util.Log.d(
                "MobsterPlaybackMetrics",
                "surface=home source_registered index=" + index +
                    " current=" + homePreloadPolicy.currentIndex +
                    " count=" + preloadedHomeSources.size
            )
        } catch (error: Exception) {
            android.util.Log.w("MobsterPreload", "Unable to register Home media source type=${error.javaClass.simpleName}")
        }
    }

    private fun resolvedAudioHeaders(resolved: JSONObject): Map<String, String> {
        val headers = resolved.optJSONObject("audio_headers") ?: resolved.optJSONObject("http_headers") ?: JSONObject()
        return buildMap {
            val keys = headers.keys()
            while (keys.hasNext()) { val key = keys.next(); put(key, headers.optString(key)) }
        }
    }

    private fun createResolvedMediaSource(
        json: JSONObject,
        item: MediaItem = createResolvedMediaItem(json)
    ): MediaSource {
        fun headers(name: String): Map<String, String> {
            val obj = json.optJSONObject(name) ?: return emptyMap()
            val result = linkedMapOf<String, String>()
            val keys = obj.keys()
            while (keys.hasNext()) {
                val header = keys.next()
                result[header] = obj.optString(header)
            }
            return result
        }
        val videoUrl = json.optString("video_url")
        val audioUrl = json.optString("audio_url")
        val scopedGeneration = if (MediaPlaybackCache.isAccountScoped(item.mediaId))
            json.getLong("native_session_generation") else null
        check(scopedGeneration == null || scopedGeneration == MobsterSession.sessionGeneration.value)
        return if (videoUrl.isNotBlank() && audioUrl.isNotBlank()) {
            val video = MediaPlaybackCache.mediaSourceFactory(this, headers("video_headers"), playbackIdentity = item.mediaId, sessionGeneration = scopedGeneration,
                    nativeHlsDeadlineMs = json.optLong("native_hls_deadline_ms", 0L).takeIf { it > 0L })
                .createMediaSource(item)
            val audio = MediaPlaybackCache.mediaSourceFactory(this, headers("audio_headers"), playbackIdentity = item.mediaId, sessionGeneration = scopedGeneration,
                    nativeHlsDeadlineMs = json.optLong("native_hls_deadline_ms", 0L).takeIf { it > 0L })
                .createMediaSource(MediaItem.fromUri(audioUrl))
            MergingMediaSource(true, video, audio)
        } else {
            val url = json.optString("url").ifBlank { json.optString("stream_url") }
            require(url.startsWith("https://") || url.startsWith("http://")) {
                "Resolved playback URL is invalid"
            }
            MediaPlaybackCache.mediaSourceFactory(this, headers("http_headers").ifEmpty { headers("headers") },
                playbackIdentity = item.mediaId, sessionGeneration = scopedGeneration,
                    nativeHlsDeadlineMs = json.optLong("native_hls_deadline_ms", 0L).takeIf { it > 0L })
                .createMediaSource(item)
        }
    }

    private fun clearSavedPlayback() {
        preferences.edit().remove(KEY_ACTIVE_PLAYBACK_KEY)
            .remove(KEY_ACTIVE_PLAYBACK_DESCRIPTOR).remove(KEY_PLAY_WHEN_READY).apply()
    }

    private fun pauseForBackgroundInternal() {
        if (!::player.isInitialized || ownsMusic()) return
        restoreJob?.cancel()
        restoreJob = null
        // Keep the video-only app-background policy; cancel in-flight queue
        // resolution so it cannot unexpectedly start after backgrounding.
        if (audioUiSession.value?.loading == true) cancelAudioQueue()
        audioGeneration++
        player.pause()
        persistPlaybackPosition()
        preferences.edit().putBoolean(KEY_PLAY_WHEN_READY, false).apply()
        // Remove external transport controls so they cannot restart video.
        mediaSession?.release()
        mediaSession = null
        stopSelf()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP_PLAYBACK) {
            localBinder.stopPlayback(preserveVideoHandoff = ownsMusic())
            return START_NOT_STICKY
        }
        if (intent?.action == ACTION_PAUSE_FOR_BACKGROUND) {
            pauseForBackgroundInternal()
            return START_NOT_STICKY
        }
        if (intent?.action == ACTION_RESET_HOME_PRELOADS) {
            resetHomePreloadWindow()
        }
        if (intent?.action == ACTION_PRELOAD_RESOLVED) {
            val pageUrl = intent.getStringExtra(EXTRA_PRELOAD_URL).orEmpty()
            val title = intent.getStringExtra(EXTRA_PRELOAD_TITLE).orEmpty()
            val payload = intent.getStringExtra(EXTRA_PRELOAD_PAYLOAD).orEmpty()
            val index = intent.getIntExtra(EXTRA_PRELOAD_INDEX, -1)
            intentCurrentIndex = intent.getIntExtra(EXTRA_PRELOAD_CURRENT_INDEX, C.INDEX_UNSET)
            if (pageUrl.isNotBlank() && payload.isNotBlank()) {
                registerHomePreload(pageUrl, title, payload, index)
            }
        }
        return super.onStartCommand(intent, flags, startId)
    }

    override fun onBind(intent: Intent?): IBinder {
        return if (intent?.action == ACTION_LOCAL_BIND) localBinder
        else requireNotNull(super.onBind(intent)) { "MediaSessionService did not provide its session binder" }
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? =
        mediaSession?.takeIf { controllerInfo.isTrusted || controllerInfo.packageName == packageName }

    override fun onTaskRemoved(rootIntent: Intent?) {
        persistPlaybackPosition()
        if (!ownsMusic() && !player.isPlaying) stopSelf()
    }

    /**
     * Playback descriptors may contain signed URLs, cookies, and authorization
     * headers. Encrypt them with an Android Keystore key instead of persisting
     * those credentials as plaintext in SharedPreferences.
     */
    private fun playbackDescriptorKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keyStore.getKey(KEY_PLAYBACK_DESCRIPTOR_KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_PLAYBACK_DESCRIPTOR_KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }

    private fun encryptPlaybackDescriptor(value: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, playbackDescriptorKey())
        val encrypted = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
        val payload = cipher.iv + encrypted
        return "v1:" + Base64.encodeToString(payload, Base64.NO_WRAP)
    }

    private fun decryptPlaybackDescriptor(value: String): String {
        // Migrate descriptors written by earlier builds: encrypt them on the
        // next playback write, but never treat ciphertext as a URL/JSON string.
        if (!value.startsWith("v1:")) return value
        val payload = Base64.decode(value.substring(3), Base64.NO_WRAP)
        require(payload.size > 12) { "Saved playback descriptor is truncated" }
        val iv = payload.copyOfRange(0, 12)
        val ciphertext = payload.copyOfRange(12, payload.size)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, playbackDescriptorKey(), GCMParameterSpec(128, iv))
        return cipher.doFinal(ciphertext).toString(Charsets.UTF_8)
    }

    private fun savedVideoPosition(key: String, contentContext: CatalogContentContext?): Long {
        // The catalogue store already keys progress by exact movie/episode identity.
        // Never fall back to a legacy URL-only checkpoint for an episode.
        if (contentContext != null) {
            val progress = LocalPlaybackProgressStore.get(this, LocalPlaybackProgressStore.key(key, contentContext))
            return progress?.resumePositionMs() ?: 0L
        }
        return preferences.getLong(positionKey(key), 0L).coerceAtLeast(0L)
    }

    private fun persistPlaybackPosition() {
        if (!::player.isInitialized) return
        val key = activePlaybackKey ?: return
        activeOfflineProgressKey?.let { progressKey ->
            if (player.currentMediaItem?.mediaId != key || player.playbackState == Player.STATE_IDLE ||
                player.isCurrentMediaItemLive) return
            LocalPlaybackProgressStore.save(this, progressKey, player.currentPosition, player.duration,
                completed = player.playbackState == Player.STATE_ENDED)
            preferences.edit().putBoolean(KEY_PLAY_WHEN_READY, player.playWhenReady).apply()
            return
        }
        val contentContext = activeCatalogContext
        if (contentContext != null) {
            // A catalogue transition must not checkpoint the outgoing player under
            // the incoming episode identity. Live streams do not have resume points.
            if (player.currentMediaItem?.mediaId != key || player.playbackState == Player.STATE_IDLE ||
                player.isCurrentMediaItemLive) return
            LocalPlaybackProgressStore.save(this, LocalPlaybackProgressStore.key(key, contentContext),
                player.currentPosition, player.duration, completed = player.playbackState == Player.STATE_ENDED)
            preferences.edit().putBoolean(KEY_PLAY_WHEN_READY, player.playWhenReady).apply()
            return
        }
        if (player.playbackState == Player.STATE_ENDED) {
            preferences.edit().remove(positionKey(key)).apply()
            return
        }
        preferences.edit().putLong(positionKey(key), player.currentPosition.coerceAtLeast(0L))
            .putBoolean(KEY_PLAY_WHEN_READY, player.playWhenReady).apply()
    }

    private fun positionKey(key: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(key.toByteArray(Charsets.UTF_8))
        return "position_" + digest.joinToString("") { "%02x".format(it) }
    }

    override fun onDestroy() {
        destroying = true
        restrictedOwner.value = null
        persistPlaybackPosition()
        progressHandler.removeCallbacksAndMessages(null)
        cancelAudioQueue(preserveCheckpoint = true)
        restoreScope.cancel()
        isPlaying = false
        if (runningInstance === this) {
            runningInstance = null
            musicActive.value = false
        }
        mediaSession?.release()
        mediaSession = null
        if (::player.isInitialized) {
            adaptiveQualityController?.release()
            adaptiveQualityController = null
            player.stop()
            player.clearMediaItems()
            if (::preloadManager.isInitialized) {
                releaseActiveWarmAudio()
                preloadManager.release()
            }
            player.release()
        }
        preloadedHomeSources.clear()
        progressHandler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }

    companion object {
        private const val AUDIO_WARM_RANK = 1000000
        @Volatile private var runningInstance: MobsterPlaybackService? = null

        private val musicActive = MutableStateFlow(false)
        internal val musicSessionActive: StateFlow<Boolean> = musicActive
        private val musicYieldedToShorts = MutableStateFlow(false)
        internal val musicSuspendedForShorts: StateFlow<Boolean> = musicYieldedToShorts

        /** Official/provider watch surfaces may dismiss without a native item. */
        internal fun restoreSuspendedMusicIfIdle() {
            val service = runningInstance ?: return
            if (!service::player.isInitialized || service.destroying || VideoPresentation.active ||
                service.activePlaybackKey != null || service.restrictedOwner.value != null ||
                service.ownsMusic()) return
            if ((service.suspendedAudioUiSession != null ||
                    service.preferences.getBoolean(KEY_MUSIC_QUEUE_SUSPENDED, false)) &&
                service.restoreMusicQueue(allowSuspended = true)) service.ensureMediaSession()
        }

        internal fun permitsNativeShorts(): Boolean {
            if (VideoPresentation.active || (musicActive.value && !musicYieldedToShorts.value)) return false
            val service = runningInstance ?: return true
            if (service.restrictedOwner.value != null) return false
            return !service::player.isInitialized || !service.player.playWhenReady ||
                service.activePlaybackKey == null
        }

        /** Explicit Shorts play suspends the managed music queue without dismissing it.
         * Pending audio resolution also observes playRequested=false before starting. */
        internal fun yieldMusicToShorts() {
            val service = runningInstance ?: return
            if (!service::player.isInitialized || service.destroying || !service.ownsMusic()) return
            if (service.audioUiSession.value == null) {
                // An unmanaged legacy audio item has no queue to preserve.
                service.localBinder.stopPlayback()
                return
            }
            service.localBinder.pauseAudio()
            service.persistPlaybackPosition()
            musicYieldedToShorts.value = true
        }

        /** Called only by explicit music-row actions; never enqueues from an implicit feed request. */
        internal fun enqueueMusic(track: PlayerQueueItem, playNext: Boolean): QueueInsertResult {
            val service = runningInstance ?: return QueueInsertResult.NO_SESSION
            val session = service.audioUiSession.value ?: return QueueInsertResult.NO_SESSION
            if (service.destroying || session.feedOwner != MobsterSession.accountId.value ||
                session.sessionGeneration != MobsterSession.sessionGeneration.value ||
                session.queue.size >= 100 || session.queue.size + session.history.size >= 200 ||
                MobsterPlaybackRouter.youtubeVideoId(track.url) != null ||
                !MobsterSavedMusic.canStore(track.url)) return QueueInsertResult.REJECTED
            service.updateAudioTimeline { it.enqueue(track, playNext) }
            return QueueInsertResult.ADDED
        }

        /** Browsing never stops music; an explicit replacement or close may. */
        fun stopForSurfaceChange() {
            runningInstance?.let { service ->
                if (service::player.isInitialized && !service.ownsMusic())
                    service.localBinder.stopPlayback(preserveMusic = true, preserveVideoHandoff = true)
            }
        }

        internal fun toggleVideo(key: String) {
            val service = runningInstance ?: return
            if (service.activePlaybackKey != key || service.ownsMusic()) return
            with(service.player) {
                if (playWhenReady && playbackState != Player.STATE_ENDED) pause() else {
                    if (playbackState == Player.STATE_ENDED) seekToDefaultPosition()
                    shortsNativeOwnership.revoke()
                    play()
                }
            }
        }

        /** Hiding the in-app mini player pauses only its owned video, never music. */
        internal fun pauseHiddenVideo(key: String, contentContext: CatalogContentContext?): Boolean? {
            val service = runningInstance ?: return null
            if (!service::player.isInitialized || !service.localBinder.ownsVideo(key, contentContext)) return null
            val wasPlaying = service.player.playWhenReady && service.player.playbackState != Player.STATE_ENDED
            service.player.pause()
            return wasPlaying
        }

        internal fun resumeHiddenVideo(key: String, contentContext: CatalogContentContext?) {
            val service = runningInstance ?: return
            if (service::player.isInitialized && service.localBinder.ownsVideo(key, contentContext) &&
                service.player.playbackState != Player.STATE_ENDED) service.localBinder.resume()
        }

        /** A new explicit selection replaces unrelated media immediately; surface handoffs do not. */
        internal fun selectExplicitVideo(key: String, contentContext: CatalogContentContext? = null) {
            shortsNativeOwnership.revoke()
            val service = runningInstance ?: return
            // A pending process-restoration request is not an active media item.
            // Cancel it even if the player has not been assigned a key yet.
            service.restoreJob?.cancel()
            service.restoreJob = null
            if (service::player.isInitialized &&
                (service.ownsMusic() || service.activePlaybackKey != key ||
                    service.activeCatalogContext != contentContext) &&
                (service.activePlaybackKey != null || service.ownsMusic())) {
                service.localBinder.stopPlayback(preserveMusic = true)
            }
        }

        internal fun stopForExplicitVideo() {
            shortsNativeOwnership.revoke()
            runningInstance?.let { service ->
                if (service::player.isInitialized) service.localBinder.stopPlayback(preserveMusic = true)
            }
        }

        /** Drop obsolete speculative Home sources without touching the active player or Music. */
        internal fun retainHomeSuccessor(activeUrl:String, nextUrl:String?) {
            val service=runningInstance ?: return
            if(!service::player.isInitialized || !service::preloadManager.isInitialized ||
                service.activeAudioOnly || service.activePlaybackKey!=activeUrl) return
            val iterator=service.preloadedHomeSources.entries.iterator()
            var changed=false
            while(iterator.hasNext()) {
                val entry=iterator.next()
                if(entry.key!=activeUrl && entry.key!=nextUrl) {
                    service.preloadManager.remove(entry.value.source)
                    iterator.remove()
                    changed=true
                }
            }
            if(changed) service.preloadManager.invalidate()
        }

        /** Main-thread, best-effort warmup: never create/restart a stopped service. */
        internal fun submitHomePreload(activeUrl: String, pageUrl: String, title: String,
                                       payload: String, index: Int, activeIndex: Int) {
            val service = runningInstance ?: return
            if (!service::player.isInitialized || service.activeAudioOnly ||
                service.activePlaybackKey != activeUrl || activeIndex < 0 ||
                index != activeIndex + 1) return
            service.intentCurrentIndex = activeIndex
            service.registerHomePreload(pageUrl, title, payload, index)
        }

        /** Pause active video when the app leaves the foreground; never resume it automatically. */
        fun restoreVideoSession() {
            val service = runningInstance ?: return
            if (service.activePlaybackKey != null && !service.ownsMusic()) service.ensureMediaSession()
        }

        fun pauseForBackground() {
            runningInstance?.pauseForBackgroundInternal()
        }

        @Volatile var isPlaying: Boolean = false
            private set
        const val ACTION_LOCAL_BIND = "com.inzyhere.mobster.LOCAL_PLAYBACK_BIND"
        const val ACTION_STOP_PLAYBACK = "com.inzyhere.mobster.STOP_PLAYBACK"
        const val ACTION_PAUSE_FOR_BACKGROUND = "com.inzyhere.mobster.PAUSE_FOR_BACKGROUND"
        const val ACTION_PRELOAD_RESOLVED = "com.inzyhere.mobster.PRELOAD_RESOLVED"
        const val ACTION_RESET_HOME_PRELOADS = "com.inzyhere.mobster.RESET_HOME_PRELOADS"
        const val EXTRA_PRELOAD_URL = "preload_url"
        const val EXTRA_PRELOAD_TITLE = "preload_title"
        const val EXTRA_PRELOAD_PAYLOAD = "preload_payload"
        const val EXTRA_PRELOAD_INDEX = "preload_index"
        const val EXTRA_PRELOAD_CURRENT_INDEX = "preload_current_index"
        private const val KEY_MUSIC_QUEUE = "music_queue_v1"
        private const val KEY_MUSIC_QUEUE_SUSPENDED = "music_queue_suspended_v1"
        private const val KEY_ACTIVE_PLAYBACK_KEY = "active_playback_key"
        private const val KEY_ACTIVE_PLAYBACK_DESCRIPTOR = "active_playback_descriptor"
        private const val KEY_PLAYBACK_DESCRIPTOR_KEY_ALIAS = "mobster_playback_descriptor_v1"
        private const val KEY_PLAY_WHEN_READY = "play_when_ready"
    }
}
