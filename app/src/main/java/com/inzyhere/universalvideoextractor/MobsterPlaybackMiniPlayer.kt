package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.OpenInFull
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.draw.clipToBounds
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
    onOpen: (String, String, String, Boolean) -> Unit,
    modifier: Modifier = Modifier,
    audioOnlySurface: Boolean = false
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
    var aspect by remember(mediaUrl) { mutableFloatStateOf(16f / 9f) }
    val density = LocalDensity.current
    val audioRequest by MobsterAudioLaunch.requests.collectAsState()
    var expandSerial by remember { mutableIntStateOf(0) }
    var consumedExpandSerial by remember { mutableIntStateOf(0) }
    DisposableEffect(context, binder, resumed) {
        MobsterAudioLaunch.registerHost(context, binder != null && resumed)
        onDispose { MobsterAudioLaunch.registerHost(context, false) }
    }
    LaunchedEffect(audioRequest, binder, resumed) {
        val service = binder ?: return@LaunchedEffect
        val request = audioRequest ?: return@LaunchedEffect
        if (!resumed) return@LaunchedEffect
        val start = MobsterAudioLaunch.take(context, request) ?: return@LaunchedEffect
        try {
            context.startService(Intent(context, MobsterPlaybackService::class.java)
                .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND))
            service.startAudio(start.initial, start.queue, start.local, start.attach)
            expandSerial++
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (_: Exception) {
            android.widget.Toast.makeText(context, "Could not start music. Try again.",
                android.widget.Toast.LENGTH_SHORT).show()
        }
    }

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
            val audioSession = local.audioState.value
            audioOnly = local.isAudioOnlyPlayback || audioSession != null
            mediaUrl = audioSession?.playbackKey ?: local.currentPlaybackKey
            title = audioSession?.track?.title ?: item?.mediaMetadata?.title?.toString().orEmpty()
            artwork = audioSession?.track?.thumbnail ?: item?.mediaMetadata?.artworkUri?.toString().orEmpty()
            isPlaying = player.playWhenReady && player.playbackState != Player.STATE_ENDED
            visible = if (audioOnly && audioSession != null) true else
                item != null && mediaUrl.isNotBlank() && player.playbackState != Player.STATE_IDLE
            val videoSize = player.videoSize
            if (videoSize.width > 0 && videoSize.height > 0) {
                aspect = (videoSize.width * videoSize.pixelWidthHeightRatio / videoSize.height)
                    .takeIf { it.isFinite() && it > 0f }?.coerceIn(9f / 16f, 21f / 9f) ?: (16f / 9f)
            }
            val duration = player.duration
            progress = if (duration > 0 && !player.isCurrentMediaItemLive)
                (player.currentPosition.toDouble() / duration).toFloat().coerceIn(0f, 1f) else 0f
            delay(250)
        }
    }

    fun open() {
        if (audioOnly) {
            val local = binder ?: return
            if (local.audioState.value?.playbackKey != mediaUrl && local.currentPlaybackKey != mediaUrl) return
            val uri = local.audioState.value?.localUri ?: local.player.currentMediaItem?.localConfiguration?.uri
            context.startActivity(Intent(context, MobsterAudioPlayerActivity::class.java)
                .apply {
                    if (mediaUrl.startsWith("local-media:") && uri?.scheme in setOf("content", "file")) {
                        data = uri
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                }
                .putExtra(MobsterAudioPlayerActivity.EXTRA_ATTACH_ACTIVE, true)
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, mediaUrl)
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, title.ifBlank { "Now playing" })
                .putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, artwork))
        } else {
            val local = binder ?: return
            if (local.currentPlaybackKey != mediaUrl) return
            if (mediaUrl.startsWith("https://") || mediaUrl.startsWith("http://") ||
                MobsterCommunityMedia.isReference(mediaUrl)) {
                val handoff = MobsterVideoHandoff.nativeFor(mediaUrl)
                val original = handoff?.item
                context.startActivity(Intent(context, VideoPlayerActivity::class.java)
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, mediaUrl)
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, original?.title ?: title.ifBlank { "Now playing" })
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, original?.thumbnail ?: artwork)
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, original?.uploader.orEmpty())
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, original?.platform.orEmpty())
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_CHANNEL_ID, original?.channelId.orEmpty())
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_CHANNEL_URL, original?.channelUrl.orEmpty())
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_SURFACE, handoff?.surface ?: "home")
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_QUEUE_JSON, encodePlayerQueue(handoff?.queue.orEmpty()))
                    .putExtra(VideoPlayerActivity.EXTRA_PLAYER_CONTENT_CONTEXT, local.currentCatalogContext()?.toJsonString().orEmpty())
                    .putExtra(VideoPlayerActivity.EXTRA_ATTACH_ACTIVE_VIDEO, true))
            } else {
                val uri = local.player.currentMediaItem?.localConfiguration?.uri
                if (uri?.scheme in setOf("content", "file")) {
                    context.startActivity(Intent(context, LocalVideoPlayerActivity::class.java)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                        .putExtra(LocalVideoPlayerActivity.EXTRA_MEDIA_URI, uri.toString())
                        .putExtra(LocalVideoPlayerActivity.EXTRA_MEDIA_TITLE, title)
                        .putExtra(LocalVideoPlayerActivity.EXTRA_ATTACH_ACTIVE, true))
                } else onOpen(mediaUrl, title.ifBlank { "Now playing" }, artwork, false)
            }
        }
    }

    fun toggle() {
        val local = binder ?: return
        if (mediaUrl.isBlank()) return
        val session = local.audioState.value
        if (audioOnly && session?.playbackKey == mediaUrl && session.error.isNotBlank()) {
            local.retryAudio()
            return
        }
        if (local.currentPlaybackKey != mediaUrl) return
        val player = local.player
        if (player.playbackState == Player.STATE_ENDED) {
            player.seekTo(0L)
            player.play()
        } else if (player.playWhenReady) player.pause() else player.play()
        isPlaying = player.playWhenReady
    }

    fun close() {
        val local = binder ?: return
        if (local.currentPlaybackKey == mediaUrl || local.audioState.value?.playbackKey == mediaUrl) {
            MobsterVideoHandoff.clearNative()
            local.stopPlayback()
        }
        visible = false
    }

    if (!visible || !resumed || (audioOnlySurface && !audioOnly) || (!audioOnly && inlineOwner == mediaUrl)) return

    if (audioOnly) {
        val local = binder ?: return
        val session = local.audioState.value ?: return
        val motion = rememberMobsterPlayerMotion(local)
        LaunchedEffect(motion, expandSerial) {
            if (expandSerial != consumedExpandSerial) {
                consumedExpandSerial = expandSerial
                motion.settle(true)
            }
        }
        androidx.activity.compose.BackHandler(enabled = motion.progress > .05f) { motion.settle(false) }
        BoxWithConstraints(modifier.fillMaxWidth()) {
            val compactHeight = minOf(64.dp, maxHeight)
            val fullHeight = maxHeight
            val travel = with(density) { (fullHeight - compactHeight).toPx() }.coerceAtLeast(1f)
            val p = motion.progress
            val height = compactHeight + (fullHeight - compactHeight) * p
            Surface(Modifier.fillMaxWidth().padding(horizontal = 8.dp * (1f - p))
                .height(height).graphicsLayer { translationY = motion.downwardOverdrag }.clipToBounds(),
                shape = RoundedCornerShape(12.dp * (1f - p)),
                color = MaterialTheme.colorScheme.background,
                border = androidx.compose.foundation.BorderStroke(1.dp,
                    MaterialTheme.colorScheme.outline.copy(alpha = .2f * (1f - p)))) {
                Box(Modifier.fillMaxSize().clipToBounds()) {
                    if (p > .01f || (motion.dragging && motion.dragStartedExpanded)) {
                        Box(Modifier.align(Alignment.TopCenter).fillMaxWidth()
                            .wrapContentHeight(Alignment.Top, unbounded = true).height(fullHeight)
                            .graphicsLayer { alpha = ((p - .12f) / .50f).coerceIn(0f, 1f) }) {
                            MobsterAudioContent(local, session.track, local = session.localUri, startSession = false,
                                onMinimize = { motion.settle(false) },
                                headerDrag = Modifier.mobsterPlayerDrag(motion, travel))
                        }
                    }
                    if (p < .52f || (motion.dragging && !motion.dragStartedExpanded)) Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                        .graphicsLayer { alpha = (1f - p / .52f).coerceIn(0f, 1f) }
                        .mobsterPlayerDrag(motion, travel, onDismiss = { close() })) {
            Column {
                Row(Modifier.fillMaxWidth().clickable { motion.settle(true) }.padding(horizontal = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.size(44.dp).clip(RoundedCornerShape(8.dp)), contentAlignment = Alignment.Center) {
                        if (artwork.isNotBlank()) AsyncImage(artwork, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                        else Icon(Icons.Outlined.MusicNote, null)
                    }
                    Column(Modifier.weight(1f)) {
                        Text(title.ifBlank { "Now playing" }, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.titleSmall)
                        val artist = binder?.audioState?.value?.track?.let { it.artist.ifBlank { it.uploader } }
                            ?.takeIf { it.isNotBlank() }
                            ?: binder?.player?.currentMediaItem?.mediaMetadata?.artist?.toString().orEmpty()
                        if (artist.isNotBlank()) Text(artist, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    IconButton(onClick = { toggle() }, enabled = binder?.audioState?.value?.loading != true) {
                        Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow, if (isPlaying) "Pause" else "Play")
                    }
                    IconButton(onClick = { close() }) { Icon(Icons.Outlined.Close, "Close player") }
                }
                LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth().height(2.dp))
            }

                    }
                }
            }
        }
        return
    }

    val motion = rememberMobsterPlayerMotion("video:" + mediaUrl)
    androidx.activity.compose.BackHandler(enabled = motion.progress > .05f) { motion.settle(false) }
    BoxWithConstraints(modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)) {
        val compactWidth = minOf(if (aspect < 1f) 160.dp else 210.dp, maxWidth)
        val compactHeight = minOf(compactWidth / aspect, maxHeight)
        val expandedVideoHeight = minOf(maxWidth / aspect, maxHeight * .65f)
        val travel = with(density) { (maxHeight - compactHeight).toPx() }.coerceAtLeast(1f)
        val p = motion.progress
        val width = compactWidth + (maxWidth - compactWidth) * p
        val height = compactHeight + (maxHeight - compactHeight) * p
        val videoHeight = compactHeight + (expandedVideoHeight - compactHeight) * p
        Surface(Modifier.align(Alignment.BottomEnd).width(width).height(height)
            .graphicsLayer { translationY = motion.downwardOverdrag },
            shape = RoundedCornerShape(12.dp * (1f - p)), color = MaterialTheme.colorScheme.background) {
            Column(Modifier.fillMaxSize()) {
                Box(Modifier.fillMaxWidth().height(videoHeight).background(Color.Black)) {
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
                    Box(Modifier.matchParentSize()
                        .clickable { motion.settle(p < .5f) }
                        .mobsterPlayerDrag(motion, travel, onDismiss = { close() }))
                    Row(Modifier.fillMaxWidth().background(Color.Black.copy(alpha = .25f)),
                        horizontalArrangement = Arrangement.SpaceBetween) {
                        IconButton(onClick = { toggle() }) {
                            Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                                if (isPlaying) "Pause" else "Play", tint = Color.White)
                        }
                        Row {
                            IconButton(onClick = { motion.settle(p < .5f) }) {
                                Icon(if (p < .5f) Icons.Outlined.OpenInFull else Icons.Outlined.KeyboardArrowDown,
                                    if (p < .5f) "Expand player" else "Minimize", tint = Color.White)
                            }
                            IconButton(onClick = { close() }) { Icon(Icons.Outlined.Close, "Close player", tint = Color.White) }
                        }
                    }
                }
                LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth().height(2.dp))
                if (p > .70f) Column(Modifier.fillMaxWidth().weight(1f)) {
                    TextButton(onClick = { open() }) { Text("Open full video controls") }
                    val handoff = MobsterVideoHandoff.nativeFor(mediaUrl)
                    if (mediaUrl.startsWith("http") || MobsterCommunityMedia.isReference(mediaUrl)) {
                        val item = handoff?.item ?: PlayerQueueItem(
                            url = mediaUrl, title = title, thumbnail = artwork)
                        Box(Modifier.fillMaxWidth().weight(1f)) {
                            MobsterHostedVideoDetails(item, handoff?.queue.orEmpty(), handoff?.surface ?: "home")
                        }
                    } else Text(title.ifBlank { "Now playing" }, Modifier.padding(16.dp),
                        style = MaterialTheme.typography.titleMedium)
                }
            }
        }
    }
}
