package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.ActivityInfo
import android.net.Uri
import android.os.Bundle
import android.os.IBinder
import android.view.View
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.PlayerView
import kotlinx.coroutines.delay

@UnstableApi
class LocalVideoPlayerActivity : ComponentActivity() {
    private val playbackBinder = mutableStateOf<MobsterPlaybackService.LocalBinder?>(null)
    private var serviceBound = false

    private val serviceConnection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) {
            val binder = service as? MobsterPlaybackService.LocalBinder ?: return
            val uri = activeMediaUri ?: return
            val key = "local-media:${uri.toString().hashCode()}"
            if (!intent.getBooleanExtra(EXTRA_ATTACH_ACTIVE, false) || binder.currentPlaybackKey != key ||
                binder.player.playerError != null || binder.player.playbackState == Player.STATE_IDLE) {
            binder.playLocalMedia(
                uri = uri,
                title = activeMediaTitle,
                playbackKey = "local-media:${uri.toString().hashCode()}",
                audioOnly = contentResolver.getType(uri)?.startsWith("audio/", true) == true
            )
            }
            playbackBinder.value = binder
        }

        override fun onServiceDisconnected(name: ComponentName?) {
            playbackBinder.value = null
        }
    }

    private var activeMediaUri: Uri? = null
    private var activeMediaTitle: String = "Downloaded media"

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        activeMediaUri = intent.getStringExtra(EXTRA_MEDIA_URI)?.let(Uri::parse)
        activeMediaTitle = intent.getStringExtra(EXTRA_MEDIA_TITLE)
            .orEmpty().ifBlank { "Downloaded media" }
        val mediaUri = activeMediaUri
        if (mediaUri == null || (!mediaUri.scheme.equals("content", true) &&
                !mediaUri.scheme.equals("file", true))
        ) {
            finish()
            return
        }

        val isAudio = runCatching { contentResolver.getType(mediaUri)?.startsWith("audio/", true) == true }.getOrDefault(false) ||
            mediaUri.lastPathSegment.orEmpty().substringAfterLast('.', "").lowercase() in setOf("mp3", "m4a", "aac", "ogg", "opus", "wav", "flac")
        if (isAudio) {
            startActivity(Intent(this, MobsterAudioPlayerActivity::class.java)
                .setData(mediaUri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, activeMediaTitle))
            finish()
            return
        }
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
        androidx.core.view.WindowCompat.setDecorFitsSystemWindows(window, false)
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = (
            View.SYSTEM_UI_FLAG_FULLSCREEN or
                View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE or
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
            )

        setContent {
            MobsterAppTheme {
                val binder by playbackBinder
                androidx.activity.compose.BackHandler { MobsterVideoHandoff.minimize(this@LocalVideoPlayerActivity) }
                if (binder == null) {
                    Box(Modifier.fillMaxSize().background(Color.Black), contentAlignment = Alignment.Center) {
                        androidx.compose.material3.CircularProgressIndicator(color = Color.White)
                    }
                } else {
                    LocalPersistentMediaSurface(
                        binder = binder!!,
                        title = activeMediaTitle,
                        onBack = { MobsterVideoHandoff.minimize(this@LocalVideoPlayerActivity) }
                    )
                }
            }
        }

        val serviceIntent = Intent(this, MobsterPlaybackService::class.java)
            .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND)
        // Starting before binding lets the same service/player outlive this
        // Activity. The Activity owns only a view attachment, never the player.
        startService(serviceIntent)
        serviceBound = bindService(serviceIntent, serviceConnection, Context.BIND_AUTO_CREATE)
    }

    override fun onDestroy() {
        if (serviceBound) runCatching { unbindService(serviceConnection) }
        serviceBound = false
        super.onDestroy()
    }

    companion object {
        const val EXTRA_MEDIA_URI = "com.inzyhere.mobster.LOCAL_MEDIA_URI"
        const val EXTRA_ATTACH_ACTIVE = "mobster.local.ATTACH_ACTIVE"
        const val EXTRA_MEDIA_TITLE = "com.inzyhere.mobster.LOCAL_MEDIA_TITLE"
    }
}

@androidx.compose.runtime.Composable
@UnstableApi
private fun LocalPersistentMediaSurface(
    binder: MobsterPlaybackService.LocalBinder,
    title: String,
    onBack: () -> Unit
) {
    val context = LocalContext.current
    val player = binder.player
    val persistentPlayer = player
    var isPlaying by remember(player) { mutableStateOf(player.isPlaying) }
    var controlsVisible by remember(player) { mutableStateOf(true) }
    var controlsRevision by remember(player) { mutableStateOf(0) }
    var positionMs by remember(player) { mutableLongStateOf(player.currentPosition.coerceAtLeast(0L)) }
    var durationMs by remember(player) { mutableLongStateOf(player.duration.takeIf { it > 0L } ?: 0L) }

    LaunchedEffect(player) {
        while (true) {
            isPlaying = player.isPlaying
            positionMs = player.currentPosition.coerceAtLeast(0L)
            durationMs = player.duration.takeIf { it > 0L } ?: 0L
            delay(250L)
        }
    }

    LaunchedEffect(controlsRevision, controlsVisible, isPlaying) {
        if (controlsVisible && isPlaying) {
            delay(3_000L)
            controlsVisible = false
        }
    }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { viewContext ->
                PlayerView(viewContext).apply {
                    useController = false
                    resizeMode = AspectRatioFrameLayout.RESIZE_MODE_FIT
                    setShutterBackgroundColor(android.graphics.Color.BLACK)
                    setKeepContentOnPlayerReset(true)
                    setPlayer(persistentPlayer)
                }
            },
            update = { view ->
                view.setPlayer(player)
                view.useController = false
            },
            onRelease = { view -> view.player = null }
        )

        Box(
            Modifier.fillMaxSize().mobsterMinimizeDrag(onMinimize = onBack).pointerInput(player) {
                detectTapGestures(onTap = {
                    controlsVisible = true
                    controlsRevision++
                })
            }
        )

        if (controlsVisible) {
            IconButton(
                onClick = onBack,
                modifier = Modifier.align(Alignment.TopStart).padding(12.dp)
            ) {
                Icon(Icons.Outlined.ArrowBack, contentDescription = "Back", tint = Color.White)
            }
            Text(
                title,
                modifier = Modifier.align(Alignment.TopStart).padding(start = 60.dp, top = 24.dp, end = 60.dp),
                color = Color.White,
                style = MaterialTheme.typography.titleSmall,
                maxLines = 1
            )
        }

        MobsterPlayerChrome(
            mediaTitle = title,
            isFullscreen = true,
            controlsVisible = controlsVisible,
            isPlaying = isPlaying,
            positionMs = positionMs,
            durationMs = durationMs,
            showFullscreenButton = false,
            onPlayPause = {
                if (player.isPlaying) player.pause() else player.play()
                isPlaying = player.isPlaying
                controlsVisible = true
                controlsRevision++
            },
            onToggleFullscreen = {},
            onSeek = { target ->
                player.seekTo(target.coerceAtLeast(0L))
                positionMs = target.coerceAtLeast(0L)
                controlsVisible = true
                controlsRevision++
            },
            modifier = Modifier.fillMaxSize()
        )
    }
}
