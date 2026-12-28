package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import androidx.compose.foundation.background
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import coil.request.ImageRequest
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.SkipNext
import androidx.compose.material.icons.outlined.SkipPrevious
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
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.Player
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow

// Layout clearance is shared by the player and its host scroll tails.
internal val MobsterMusicMiniPlayerHeight = 64.dp

/** Home's visible inline video owns the native surface until it leaves the card. */
internal object MobsterInlineVideoSurface {
    val owner = MutableStateFlow<String?>(null)
}

@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun MobsterPlaybackMiniPlayer(
    onOpen: (String, String, String, Boolean) -> Unit,
    modifier: Modifier = Modifier,
    audioOnlySurface: Boolean = false,
    onMusicVisibleChanged: (Boolean) -> Unit = {},
    onMusicExpandedChanged: (Boolean) -> Unit = {}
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
    val density = LocalDensity.current
    val audioRequest by MobsterAudioLaunch.requests.collectAsState()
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
            if (!start.attach) VideoPresentation.close()
            service.startAudio(start.initial, start.queue, start.local, start.attach)
            // Browsing starts playback in the compact player. Expand only by tapping/swiping it.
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
            val duration = player.duration
            progress = if (duration > 0 && !player.isCurrentMediaItemLive)
                (player.currentPosition.toDouble() / duration).toFloat().coerceIn(0f, 1f) else 0f
            delay(250)
        }
    }

    fun open(startCompact: Boolean) {
        val local = binder ?: return
        if (local.currentPlaybackKey != mediaUrl) return
        if (mediaUrl.startsWith("https://") || mediaUrl.startsWith("http://") ||
            MobsterCommunityMedia.isReference(mediaUrl)) {
            val handoff = MobsterVideoHandoff.nativeFor(mediaUrl)
            val original = handoff?.item
            launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION)
                .putExtra(VideoRequest.EXTRA_PLAYER_URL, mediaUrl)
                .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, original?.title ?: title.ifBlank { "Now playing" })
                .putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, original?.thumbnail ?: artwork)
                .putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, original?.uploader.orEmpty())
                .putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, original?.platform.orEmpty())
                .putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, original?.channelId.orEmpty())
                .putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL, original?.channelUrl.orEmpty())
                .putExtra(VideoRequest.EXTRA_PLAYER_CREATOR_AVATAR, original?.creatorAvatar.orEmpty())
                .putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, handoff?.surface ?: "home")
                .putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_STREAM_ID, handoff?.liveStreamId)
                .putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_PROVIDER, handoff?.liveProvider)
                .putExtra(VideoRequest.EXTRA_MOBSTER_LIVE_PROVIDER_STREAM_ID, handoff?.liveProviderStreamId)
                .putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON, encodePlayerQueue(handoff?.queue.orEmpty()))
                .putExtra(VideoRequest.EXTRA_PLAYER_CONTENT_CONTEXT, local.currentCatalogContext()?.toJsonString().orEmpty())
                .putExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, true)
                .putExtra(VideoRequest.EXTRA_START_COMPACT, startCompact))
        } else {
            val uri = local.player.currentMediaItem?.localConfiguration?.uri
            if (uri?.scheme in setOf("content", "file")) {
                val handoff = MobsterVideoHandoff.nativeFor(mediaUrl)
                launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    .putExtra(VideoRequest.EXTRA_PLAYER_URL, uri.toString())
                    .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, title)
                    .putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, handoff?.surface ?: "downloads")
                    .putExtra(VideoRequest.EXTRA_RETURN_TO_PLAYLIST, handoff?.offlinePlaylistId != null)
                    .putExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_ID, handoff?.offlinePlaylistId)
                    .putExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_POSITION, handoff?.offlinePlaylistPosition ?: 0)
                    .putExtra(VideoRequest.EXTRA_ATTACH_ACTIVE_VIDEO, true)
                    .putExtra(VideoRequest.EXTRA_START_COMPACT, startCompact))
            } else onOpen(mediaUrl, title.ifBlank { "Now playing" }, artwork, false)
        }
    }

    fun toggle() {
        val local = binder ?: return
        if (mediaUrl.isBlank()) return
        val session = local.audioState.value
        if (audioOnly && session?.playbackKey == mediaUrl) {
            local.toggleAudioPlayback()
            return
        }
        if (local.currentPlaybackKey != mediaUrl) return
        val player = local.player
        if (player.playbackState == Player.STATE_ENDED) {
            player.seekTo(0L)
            local.resume()
        } else if (player.playWhenReady) player.pause() else local.resume()
        isPlaying = player.playWhenReady
    }

    fun close() {
        val local = binder ?: return
        if (local.currentPlaybackKey == mediaUrl || local.audioState.value?.playbackKey == mediaUrl) {
            local.stopPlayback(preserveMusic = !audioOnly, restoreSuspendedMusic = !audioOnly,
                preserveVideoHandoff = audioOnly)
        }
        visible = false
    }

    val showPlayer = !VideoPresentation.active && visible && resumed &&
        !(audioOnlySurface && !audioOnly) && (audioOnly || inlineOwner != mediaUrl)
    val liveAudioSession = binder?.audioState?.collectAsState()?.value
    val showMusic = showPlayer && audioOnly && liveAudioSession != null
    val reportVisible by rememberUpdatedState(onMusicVisibleChanged)
    val reportExpanded by rememberUpdatedState(onMusicExpandedChanged)
    DisposableEffect(showMusic) {
        reportVisible(showMusic)
        onDispose { reportVisible(false) }
    }
    if (!showPlayer) return

    if (audioOnly) {
        val local = binder ?: return
        val session = liveAudioSession ?: return
        val localMetadata by produceState<LocalMusicMetadata?>(null, session.localUri) {
            value = null
            val uri = session.localUri ?: return@produceState
            value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                readLocalMusicMetadata(context, uri)
            }
        }
        val coverOwner by MobsterSession.accountId.collectAsState()
        val coverModel = if (session.feedOwner == coverOwner)
            musicArtworkModel(session.track.url, session.track.thumbnail) else null
        val miniArtwork = remember(localMetadata?.artwork, coverModel) {
            (coverModel as? android.graphics.Bitmap) ?: localMetadata?.artwork ?: (coverModel as? String)?.let {
                ImageRequest.Builder(context).data(it).allowHardware(false).crossfade(true).build()
            }
        }
        val colors = MaterialTheme.colorScheme
        val light = colors.background.luminance() > .5f
        val glassForeground = if (light) MobsterPalette.LightGlassForeground else MobsterPalette.DarkGlassForeground
        // Restore the compact capsule only: a tinted translucent backing and opaque controls.
        val miniBackground = MobsterPalette.glassFill(light)
        val motion = rememberMobsterPlayerMotion(local)
        val expanded = motion.progress >= .99f
        DisposableEffect(expanded) {
            reportExpanded(expanded)
            onDispose { reportExpanded(false) }
        }
        androidx.activity.compose.BackHandler(enabled = motion.progress > .05f) { motion.settle(false) }
        BoxWithConstraints(modifier.fillMaxWidth()) {
            val compactHeight = minOf(MobsterMusicMiniPlayerHeight, maxHeight)
            // Keep a useful title width on unusually narrow displays; track swipes and
            // accessibility actions still work there.
            val showSkipButtons = maxWidth >= 280.dp
            val fullHeight = maxHeight
            val travel = with(density) { (fullHeight - compactHeight).toPx() }.coerceAtLeast(1f)
            val p = motion.progress
            val height = compactHeight + (fullHeight - compactHeight) * p
            val compactShape = RoundedCornerShape(32.dp * (1f - p))
            val blur = Modifier.mobsterBackdrop(light)
            Surface(Modifier.fillMaxWidth().padding(horizontal = 8.dp * (1f - p))
                .height(height).graphicsLayer { translationY = motion.downwardOverdrag }
                .clip(compactShape).then(if (p < .52f) blur else Modifier),
                shape = compactShape,
                color = lerp(miniBackground, colors.background, p),
                contentColor = glassForeground,
                border = if (p < 1f) BorderStroke(1.dp, glassForeground.copy(alpha = .12f * (1f - p))) else null,
                tonalElevation = 0.dp,
                shadowElevation = 0.dp) {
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
            Column(Modifier.fillMaxWidth().padding(bottom = 4.dp)) {
                Row(Modifier.fillMaxWidth().height(56.dp).clickable { motion.settle(true) }.padding(horizontal = 6.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    Box(Modifier.size(44.dp).clip(CircleShape), contentAlignment = Alignment.Center) {
                        if (miniArtwork != null) AsyncImage(miniArtwork, null, Modifier.fillMaxSize(),
                            contentScale = ContentScale.Crop)
                        else Icon(Icons.Outlined.MusicNote, null)
                    }
                    val canNext = session.queue.isNotEmpty() || (session.repeatMode == 2 && session.history.isNotEmpty())
                    Column(Modifier.weight(1f).semantics {
                        customActions = listOf(
                            CustomAccessibilityAction("Previous track") {
                                local.previousAudio(); true
                            },
                            CustomAccessibilityAction("Next track") {
                                if (canNext) local.nextAudio()
                                canNext
                            },
                            CustomAccessibilityAction("Close player") { close(); true }
                        )
                    }.pointerInput(session.timeline.current.id) {
                        var delta = 0f
                        detectHorizontalDragGestures(
                            onDragStart = { delta = 0f },
                            onHorizontalDrag = { change, amount -> change.consume(); delta += amount },
                            onDragEnd = {
                                if (delta < -42.dp.toPx() && canNext) local.nextAudio()
                                else if (delta > 42.dp.toPx()) local.previousAudio()
                            }
                        )
                    }) {
                        Text(localMetadata?.title?.takeIf { it.isNotBlank() } ?: session.track.title.ifBlank { "Now playing" },
                            maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
                        val artist = if (session.error == NativePlaybackAccess.MESSAGE) "Native playback unavailable"
                            else localMetadata?.artist?.takeIf { it.isNotBlank() }
                                ?: session.track.artist.ifBlank { session.track.uploader }
                        if (artist.isNotBlank()) Text(artist, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.bodySmall, color = glassForeground)
                    }
                    val skipColors = IconButtonDefaults.filledIconButtonColors(
                        containerColor = colors.background, contentColor = glassForeground)
                    if (showSkipButtons) FilledIconButton(
                        onClick = { local.previousAudio() }, modifier = Modifier.size(40.dp),
                        enabled = session.history.isNotEmpty() || local.currentPlaybackKey == session.playbackKey,
                        colors = skipColors) {
                        Icon(Icons.Outlined.SkipPrevious, "Previous track", Modifier.size(20.dp))
                    }
                    FilledIconButton(onClick = { toggle() }, enabled = !session.loading && session.error != NativePlaybackAccess.MESSAGE,
                        modifier = Modifier.size(46.dp),
                        colors = IconButtonDefaults.filledIconButtonColors(
                            containerColor = if (light) MobsterPalette.Black else MobsterPalette.White,
                            contentColor = if (light) MobsterPalette.White else MobsterPalette.Black)) {
                        if (session.loading) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp,
                            color = LocalContentColor.current)
                        else Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                            if (isPlaying) "Pause" else "Play", Modifier.size(24.dp))
                    }
                    if (showSkipButtons) FilledIconButton(
                        onClick = { local.nextAudio() }, modifier = Modifier.size(40.dp),
                        enabled = canNext, colors = skipColors) {
                        Icon(Icons.Outlined.SkipNext, "Next track", Modifier.size(20.dp))
                    }
                }
                LinearProgressIndicator(progress = { progress }, modifier = Modifier.fillMaxWidth()
                    .padding(horizontal = 20.dp).height(2.dp),
                    color = MobsterPalette.BrandRed, trackColor = colors.background.copy(alpha = .84f))
            }

                    }
                }
            }
        }
        return
    }

    // Regular video must never create a second floating PlayerView or a second
    // motion controller. Once an inline card relinquishes ownership, enter
    // the same watch host directly in compact mode. Music retains its own UI.
    LaunchedEffect(binder, mediaUrl, resumed, inlineOwner, visible) {
        // Give the old inline card its disposal/ownership update before adopting it.
        delay(80L)
        if (!VideoPresentation.active && MobsterInlineVideoSurface.owner.value != mediaUrl &&
            visible && resumed && !audioOnly && binder?.currentPlaybackKey == mediaUrl) {
            open(startCompact = true)
        }
    }
}
