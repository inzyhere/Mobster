package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.os.Binder
import android.os.IBinder
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.MediaSource
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService

/**
 * Owns the app's primary player independently of VideoPlayerActivity.
 * The UI binds locally for rendering while MediaSession exposes system controls
 * and allows playback to survive Activity teardown.
 */
@OptIn(UnstableApi::class)
class MobsterPlaybackService : MediaSessionService() {
    private lateinit var player: ExoPlayer
    private var mediaSession: MediaSession? = null
    private var activePlaybackKey: String? = null
    private val localBinder = LocalBinder()

    inner class LocalBinder : Binder() {
        val player: ExoPlayer
            get() = this@MobsterPlaybackService.player

        fun play(source: MediaSource, playbackKey: String) {
            if (activePlaybackKey == playbackKey) return
            activePlaybackKey = playbackKey
            player.setMediaSource(source)
            player.prepare()
            player.playWhenReady = true
        }

        fun pause() = player.pause()
        fun resume() = player.play()
        fun stopPlayback() {
            player.stop()
            player.clearMediaItems()
            activePlaybackKey = null
            stopSelf()
        }
    }

    override fun onCreate() {
        super.onCreate()
        player = ExoPlayer.Builder(this)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(C.USAGE_MEDIA)
                    .setContentType(C.AUDIO_CONTENT_TYPE_MOVIE)
                    .build(),
                true
            )
            .setHandleAudioBecomingNoisy(true)
            .build()
        mediaSession = MediaSession.Builder(this, player).build()
    }

    override fun onBind(intent: Intent?): IBinder {
        return if (intent?.action == ACTION_LOCAL_BIND) localBinder else super.onBind(intent)
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? =
        mediaSession?.takeIf { controllerInfo.isTrusted || controllerInfo.packageName == packageName }

    override fun onTaskRemoved(rootIntent: Intent?) {
        if (!player.isPlaying) stopSelf()
    }

    override fun onDestroy() {
        mediaSession?.run {
            player.release()
            release()
        }
        mediaSession = null
        super.onDestroy()
    }

    companion object {
        const val ACTION_LOCAL_BIND = "com.inzyhere.mobster.LOCAL_PLAYBACK_BIND"
    }
}
