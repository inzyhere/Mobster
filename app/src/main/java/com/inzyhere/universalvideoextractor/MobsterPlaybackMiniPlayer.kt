package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.OpenInFull
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.Player
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow

/** Home's visible inline video owns the native surface until it leaves the card. */
internal object MobsterInlineVideoSurface {
    val owner = MutableStateFlow<String?>(null)
}

@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun MobsterPlaybackMiniPlayer(
    onOpen: (String, String, String, Boolean) -> Unit
) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val inlineOwner by MobsterInlineVideoSurface.owner.collectAsState()
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    var binder by remember { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    var title by remember { mutableStateOf("") }
    var artwork by remember { mutableStateOf("") }
    var mediaUrl by remember { mutableStateOf("") }
    var audioOnly by remember { mutableStateOf(false) }
    var isPlaying by remember { mutableStateOf(false) }
    var visible by remember { mutableStateOf(false) }
    var progress by remember { mutableFloatStateOf(0f) }
    var expanded by remember(mediaUrl) { mutableStateOf(false) }

    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    DisposableEffect(context) {
        val appContext = context.applicationContext
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, service: IBinder) {
                binder = service as? MobsterPlaybackService.LocalBinder
            }
            override fun onServiceDisconnected(name: ComponentName) { binder = null }
        }
        val bound = runCatching {
            appContext.bindService(Intent(appContext, MobsterPlaybackService::class.java)
                .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND), connection, Context.BIND_AUTO_CREATE)
        }.getOrDefault(false)
        onDispose {
            if (bound) runCatching { appContext.unbindService(connection) }
            binder = null
        }
    }

    LaunchedEffect(binder, resumed) {
        val local = binder
        if (local == null || !resumed) {
            visible = false
            return@LaunchedEffect
        }
        while (true) {
            val player = local.player
            val item = player.currentMediaItem
            mediaUrl = local.currentPlaybackKey
            title = item?.mediaMetadata?.title?.toString().orEmpty()
            artwork = item?.mediaMetadata?.artworkUri?.toString().orEmpty()
            audioOnly = local.isAudioOnlyPlayback
            isPlaying = player.playWhenReady && player.playbackState != Player.STATE_ENDED
            visible = item != null && mediaUrl.isNotBlank() && player.playbackState != Player.STATE_IDLE
            val duration = player.duration
            progress = if (duration > 0 && !player.isCurrentMediaItemLive)
                (player.currentPosition.toDouble() / duration).toFloat().coerceIn(0f, 1f) else 0f
            delay(250)
        }
    }

    fun open() {
        if (audioOnly) {
            context.startActivity(Intent(context, MobsterAudioPlayerActivity::class.java)
                .putExtra(MobsterAudioPlayerActivity.EXTRA_ATTACH_ACTIVE, true)
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, mediaUrl)
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, title.ifBlank { "Now playing" })
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, artwork))
        } else onOpen(mediaUrl, title.ifBlank { "Now playing" }, artwork, false)
    }

    fun toggle() {
        val player = binder?.player ?: return
        if (player.playbackState == Player.STATE_ENDED) {
            player.seekTo(0L)
            player.play()
        } else if (player.playWhenReady) player.pause() else player.play()
        isPlaying = player.playWhenReady
    }

    fun close() {
        val local = binder ?: return
        if (local.currentPlaybackKey == mediaUrl) local.stopPlayback()
        visible = false
        expanded = false
    }

    if (!visible || !resumed || (!audioOnly && inlineOwner == mediaUrl)) return

    if (audioOnly) {
        Surface(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
            shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
            Column {
                Row(Modifier.fillMaxWidth().clickable { open() }.padding(horizontal = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.size(44.dp).clip(RoundedCornerShape(8.dp)), contentAlignment = Alignment.Center) {
                        if (artwork.isNotBlank()) AsyncImage(artwork, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                        else Icon(Icons.Outlined.MusicNote, null)
                    }
                    Text(title.ifBlank { "Now playing" }, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    IconButton(onClick = { toggle() }) { Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow, if (isPlaying) "Pause" else "Play") }
                    IconButton(onClick = { close() }) { Icon(Icons.Outlined.Close, "Close player") }
                }
                LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth().height(2.dp))
            }
        }
        return
    }

    BoxWithConstraints(Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)) {
        val width by animateDpAsState(
            targetValue = if (expanded) maxWidth else minOf(210.dp, maxWidth),
            animationSpec = spring(dampingRatio = 0.85f), label = "mini player width"
        )
        Surface(Modifier.align(Alignment.CenterEnd).width(width),
            shape = RoundedCornerShape(12.dp), color = Color.Black, shadowElevation = 4.dp) {
            Column {
                Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)) {
                    AndroidView(
                        modifier = Modifier.fillMaxSize(),
                        factory = { ctx -> PlayerView(ctx).apply {
                            useController = false
                            isClickable = false
                            isFocusable = false
                            setShutterBackgroundColor(android.graphics.Color.TRANSPARENT)
                            player = binder?.player
                        } },
                        update = { view -> view.player = binder?.player },
                        onRelease = { view -> view.player = null }
                    )
                    Box(Modifier.matchParentSize().clickable { expanded = !expanded }
                        .pointerInput(mediaUrl) {
                            var distance = 0f
                            detectVerticalDragGestures(
                                onDragStart = { distance = 0f },
                                onVerticalDrag = { change, amount -> change.consume(); distance += amount },
                                onDragEnd = {
                                    if (distance < -24.dp.toPx()) expanded = true
                                    else if (distance > 24.dp.toPx()) expanded = false
                                }
                            )
                        })
                    Row(Modifier.fillMaxWidth().background(Color.Black.copy(alpha = 0.30f)),
                        horizontalArrangement = Arrangement.SpaceBetween) {
                        IconButton(onClick = { toggle() }) {
                            Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow, if (isPlaying) "Pause" else "Play", tint = Color.White)
                        }
                        Row {
                            IconButton(onClick = { open() }) { Icon(Icons.Outlined.OpenInFull, "Open full player", tint = Color.White) }
                            IconButton(onClick = { close() }) { Icon(Icons.Outlined.Close, "Close player", tint = Color.White) }
                        }
                    }
                }
                LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth().height(2.dp))
                if (expanded) Text(title.ifBlank { "Now playing" }, Modifier.padding(10.dp), color = Color.White,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}
