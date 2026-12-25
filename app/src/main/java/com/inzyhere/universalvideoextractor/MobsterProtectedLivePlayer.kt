@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import android.os.SystemClock
import android.content.Context
import android.view.MotionEvent
import androidx.compose.foundation.background
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.okhttp.OkHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.ui.PlayerView
import java.time.Instant
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive

/** Foreground-only native Live viewer; no service queue, downloads, disk cache or casting. */
@OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun MobsterProtectedLivePlayer(owner: String, room: MobsterNativeLiveApi.Room, modifier: Modifier = Modifier,
                                       immersive: Boolean = false) {
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val account by MobsterSession.accountId.collectAsState()
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    var attempt by remember(owner,room.roomId) { mutableIntStateOf(0) }
    var chatOpen by remember(owner,room.roomId) { mutableStateOf(false) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    if (immersive) {
        Box(modifier.fillMaxSize().background(Color.Black)) {
            if (resumed && account == owner && room.viewerAccess && MobsterLivePlayback.configured &&
                Instant.now().isBefore(room.end)) {
                key(owner,room.roomId,attempt) {
                    ForegroundMedia(room.roomId) { player ->
                        ActiveLivePlayer(player,owner,room,Modifier.fillMaxSize(),
                            onRetry = { attempt++ }, immersive = true)
                    }
                }
            } else Text("Live playback unavailable.", color=Color.White,
                modifier=Modifier.align(Alignment.Center).padding(16.dp))
        }
        return
    }
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(room.title, style = MaterialTheme.typography.titleLarge)
        if (room.creator.isNotBlank()) Text(room.creator, style = MaterialTheme.typography.bodyMedium)
        if (resumed && account == owner && room.viewerAccess && MobsterLivePlayback.configured && Instant.now().isBefore(room.end)) {
            key(owner,room.roomId,attempt) {
                ForegroundMedia(room.roomId) { player ->
                    ActiveLivePlayer(player,owner,room,Modifier.weight(1f),onRetry = { attempt++ })
                }
            }
            TextButton(onClick = { chatOpen = !chatOpen }) { Text(if (chatOpen) "Hide chat" else "Live chat") }
            if (chatOpen) key(owner,room.roomId) {
                MobsterLiveChat(owner,room.roomId,Modifier.weight(1f))
            }
        } else Text("Live playback paused or unavailable.")
    }
}

@OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
private fun ActiveLivePlayer(player: ExoPlayer, owner: String, room: MobsterNativeLiveApi.Room, modifier: Modifier, onRetry: () -> Unit,
                             immersive: Boolean = false) {
    val context = LocalContext.current
    val grant = remember { AtomicReference<MobsterLivePlayback.Grant?>(null) }
    val http = remember { MobsterLivePlayback.http(owner,room.roomId,grant) }
    var error by remember { mutableStateOf<String?>(null) }
    var buffering by remember { mutableStateOf(true) }
    var started by remember { mutableStateOf(false) }
    var overlayChat by remember { mutableStateOf(true) }
    var muted by remember(player) { mutableStateOf(player.volume == 0f) }
    var playing by remember(player) { mutableStateOf(player.playWhenReady) }
    val began = remember { MobsterFeedMetrics.now() }
    DisposableEffect(player) {
        val listener = object : Player.Listener {
            override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
                playing=playWhenReady
            }
            override fun onPlaybackStateChanged(state: Int) {
                buffering = state == Player.STATE_BUFFERING || state == Player.STATE_IDLE
                if (state == Player.STATE_ENDED) error = "Broadcast ended. Refresh the room."
            }
            override fun onRenderedFirstFrame() {
                if (!started) {
                    started = true
                    MobsterFeedMetrics.elapsed(MobsterFeedMetrics.Surface.LIVE,
                        MobsterFeedMetrics.Metric.VIDEO_FIRST_FRAME_MS,began)
                }
            }
            override fun onPlayerError(failure: PlaybackException) {
                error = "Live playback interrupted. Retry to reconnect."
                MobsterFeedMetrics.record(MobsterFeedMetrics.Surface.LIVE,MobsterFeedMetrics.Metric.PLAYBACK_ERROR,1L)
            }
        }
        player.addListener(listener)
        onDispose {
            grant.set(null)
            player.removeListener(listener)
            http.dispatcher.cancelAll()
            http.connectionPool.evictAll()
        }
    }
    LaunchedEffect(player) {
        try {
            val first = MobsterLivePlayback.issue(owner,room.roomId)
            currentCoroutineContext().ensureActive()
            if (error != null) return@LaunchedEffect
            grant.set(first)
            val item = MediaItem.Builder().setUri(MobsterLivePlayback.manifest(room.roomId))
                .setMimeType(MimeTypes.APPLICATION_M3U8).build()
            player.setMediaSource(HlsMediaSource.Factory(OkHttpDataSource.Factory(http)).createMediaSource(item))
            player.prepare()
            player.playWhenReady = true
            var renewalExhausted = false
            while (error == null) {
                delay(1_000L)
                if (!Instant.now().isBefore(room.end)) {
                    error = "Broadcast schedule ended."
                    break
                }
                val current = grant.get() ?: break
                if (!current.valid()) {
                    error = "Live access expired. Retry to reconnect."
                    break
                }
                val left = minOf(current.deadline-SystemClock.elapsedRealtime(),
                    java.time.Duration.between(Instant.now(),current.expiry).toMillis())
                if (!renewalExhausted && left <= 45_000L && java.time.Duration.between(Instant.now(),room.end).seconds > 45) {
                    val renewed = MobsterLivePlayback.renew(owner,room.roomId,current)
                    currentCoroutineContext().ensureActive()
                    if (error != null) break
                    grant.set(renewed)
                    // No token rotation: outstanding manifest/segment requests retain
                    // their authorization. At the absolute lease cap, stop renewing.
                    renewalExhausted = !renewed.expiry.isAfter(current.expiry)
                    delay(5_000L)
                }
            }
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) {
            error = when(e.status) {
                401,403 -> "Live access denied. Sign in again or refresh."
                429 -> "Live request limit reached. Retry later."
                else -> "Live playback is not available for this room."
            }
        } catch (_: Exception) {
            error = "Could not connect to Live. Retry to reconnect."
        }
    }
    LaunchedEffect(error) {
        if (error != null) {
            grant.set(null)
            player.stop()
            player.clearMediaItems()
            http.dispatcher.cancelAll()
        }
    }
    BoxWithConstraints(modifier.fillMaxWidth().then(if (immersive) Modifier.imePadding() else Modifier),
        contentAlignment = Alignment.Center) {
        val availableHeight = maxHeight
        val showChat = immersive && overlayChat && started && error==null
        if (error == null) {
            if (immersive) {
                val mediaHeight = minOf(maxWidth * (9f / 16f), maxHeight * (if (maxHeight < 440.dp) .32f else .45f))
                Column(Modifier.fillMaxSize().background(MobsterPalette.DarkBackground).statusBarsPadding().padding(top = 56.dp)) {
                    Box(Modifier.fillMaxWidth().height(mediaHeight).background(Color.Black)) {
                        AndroidView(factory = { ctx -> LiveSwipePlayerView(ctx) },
                            modifier = Modifier.fillMaxSize(),
                            update = { MobsterVideoSurface.attach(it, player, MobsterVideoSurface.Role.RESTRICTED) },
                            onRelease = { MobsterVideoSurface.detach(it) })
                        if (started && availableHeight >= 400.dp) {
                            MobsterPulseOverlay(streamId = room.roomId, provider = "mobster",
                                providerStreamId = room.roomId, nativeRoomId = room.roomId,
                                modifier = Modifier.fillMaxSize(), compact = true)
                        }
                    }
                    VidzapTheme(darkMode = true) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 8.dp)) {
                            Text(room.title, color = Color.White, style = MaterialTheme.typography.titleLarge,
                                maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Text(listOf("LIVE", room.creator).filter { it.isNotBlank() }.joinToString(" · "),
                                color = MobsterPalette.BrandRed, style = MaterialTheme.typography.labelMedium,
                                maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Row {
                                TextButton(onClick = { player.playWhenReady = !player.playWhenReady }) {
                                    Text(if (playing) "Pause" else "Play", color = Color.White)
                                }
                                TextButton(onClick = { muted = !muted; player.volume = if (muted) 0f else 1f }) {
                                    Text(if (muted) "Unmute" else "Mute", color = Color.White)
                                }
                                TextButton(onClick = { overlayChat = !overlayChat }) {
                                    Text(if (overlayChat) "Hide chat" else "Chat", color = Color.White)
                                }
                            }
                        }
                        if (showChat) Box(Modifier.fillMaxWidth().weight(1f).navigationBarsPadding()
                            .padding(horizontal = 12.dp, vertical = 4.dp)) {
                            key(owner, room.roomId) { MobsterLiveChat(owner, room.roomId, Modifier.fillMaxSize(), immersive = true) }
                        }
                    }
                }
            } else {
                AndroidView(factory = { ctx -> PlayerView(ctx).apply { useController = true } },
                    modifier = Modifier.fillMaxSize(),
                    update = { MobsterVideoSurface.attach(it, player, MobsterVideoSurface.Role.RESTRICTED) },
                    onRelease = { MobsterVideoSurface.detach(it) })
                if (started) MobsterPulseOverlay(streamId = room.roomId, provider = "mobster",
                    providerStreamId = room.roomId, nativeRoomId = room.roomId)
            }
            if (buffering) CircularProgressIndicator()
        } else {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(error.orEmpty(), style = MaterialTheme.typography.bodyMedium,
                    color=if (immersive) Color.White else MaterialTheme.colorScheme.onSurface)
                TextButton(onClick = onRetry) { Text("Retry") }
            }
        }
    }
}


@androidx.media3.common.util.UnstableApi
private class LiveSwipePlayerView(context: Context) : PlayerView(context) {
    init {
        useController=false
        isClickable=false
        isFocusable=false
        isFocusableInTouchMode=false
        configureMobsterSubtitleStyle(12f,0.045f)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean=false
}
