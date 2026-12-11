package com.inzyhere.universalvideoextractor

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.net.Uri
import android.os.Bundle
import android.os.IBinder
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import org.json.JSONObject

/** Independent audio UI, with the existing single foreground playback service. */
@androidx.annotation.OptIn(UnstableApi::class)
class MobsterAudioPlayerActivity : ComponentActivity() {
    private var binder by mutableStateOf<MobsterPlaybackService.LocalBinder?>(null)
    private var bound = false
    private val connection = object : ServiceConnection {
        override fun onServiceConnected(name: ComponentName?, service: IBinder?) {
            binder = service as? MobsterPlaybackService.LocalBinder
        }
        override fun onServiceDisconnected(name: ComponentName?) { binder = null }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val local = intent.data?.takeIf { it.scheme in setOf("content", "file") }
        val attach = intent.getBooleanExtra(EXTRA_ATTACH_ACTIVE, false)
        val initial = PlayerQueueItem(
            url = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_URL).orEmpty(),
            title = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" },
            thumbnail = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL).orEmpty(),
            uploader = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER).orEmpty(),
            platform = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM).orEmpty()
        )
        if (local == null && !attach && initial.url.isBlank()) { finish(); return }
        val initialQueue = parsePlayerQueue(intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_QUEUE_JSON).orEmpty())
        val service = Intent(this, MobsterPlaybackService::class.java).setAction(MobsterPlaybackService.ACTION_LOCAL_BIND)
        startService(service)
        bound = bindService(service, connection, Context.BIND_AUTO_CREATE)
        setContent {
            MobsterAppTheme {
                val active = binder
                if (active == null) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    if (bound) CircularProgressIndicator() else Text("Audio service unavailable.")
                } else AudioScreen(active, initial, initialQueue, local, attach)
            }
        }
    }

    @Composable
    private fun AudioScreen(service: MobsterPlaybackService.LocalBinder, initial: PlayerQueueItem,
                            initialQueue: List<PlayerQueueItem>, local: Uri?, attach: Boolean) {
        val player = service.player
        val restored = remember(service, attach) { if (attach) service.audioSession() else null }
        var track by remember { mutableStateOf(restored?.track ?: initial) }
        var queue by remember { mutableStateOf(restored?.queue ?: if (local != null) emptyList() else initialQueue.filter { it.url != initial.url }.distinctBy { it.url }) }
        var history by remember { mutableStateOf(restored?.history.orEmpty()) }
        var shuffle by remember { mutableStateOf(restored?.shuffle ?: false) }
        var repeatMode by remember { mutableIntStateOf(restored?.repeatMode ?: 0) }
        val firstTrack = remember { track }
        var attaching by remember { mutableStateOf(attach) }
        fun expectedKey(): String = if (local != null) "local-media:" + local.toString().hashCode() else track.url
        var attempt by remember { mutableIntStateOf(0) }
        var ready by remember { mutableStateOf(false) }
        var error by remember { mutableStateOf("") }
        var position by remember { mutableLongStateOf(0L) }
        var duration by remember { mutableLongStateOf(0L) }
        var playing by remember { mutableStateOf(false) }
        var buffering by remember { mutableStateOf(true) }
        fun next() {
            if (queue.isEmpty()) return
            val index = if (shuffle) queue.indices.random() else 0
            history = (history + track).takeLast(20)
            track = queue[index]
            queue = queue.filterIndexed { i, _ -> i != index }
        }
        LaunchedEffect(service, track, attempt) {
            ready = false
            error = ""
            position = 0L
            duration = 0L
            playing = false
            buffering = true
            try {
                if (attaching && track == firstTrack && attempt == 0) {
                    check(service.isAudioOnlyPlayback && service.currentPlaybackKey == expectedKey()) { "The active track changed." }
                    attaching = false
                } else if (local != null) {
                    service.playLocalMedia(local, track.title, "local-media:" + local.toString().hashCode(), true)
                } else {
                    val result = JSONObject(PlaybackStreamResolver.resolve(this@MobsterAudioPlayerActivity, track.url,
                        "{}", forceRefresh = attempt > 0, audioOnly = true))
                    if (!result.optBoolean("ok")) {
                        error = if (result.optString("error_code") == "official_player_required")
                            "This source requires its official video player. Separate audio is not available."
                        else result.optString("error", "Audio stream unavailable.").take(240)
                        return@LaunchedEffect
                    }
                    result.put("title", track.title)
                    result.put("artist", track.artist.ifBlank { track.uploader })
                    result.put("thumbnail", track.thumbnail)
                    service.playAudioResolved(result.toString(), track.url)
                }
                ready = true
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { error = "Could not start audio playback." }
        }
        LaunchedEffect(service, ready, track, queue, history, shuffle, repeatMode) {
            if (ready) service.rememberAudioSession(MobsterPlaybackService.AudioUiSession(
                expectedKey(), track, queue, history, shuffle, repeatMode
            ))
        }
        LaunchedEffect(player, ready, track, repeatMode, shuffle, queue) {
            if (!ready) return@LaunchedEffect
            while (true) {
                val expected = expectedKey()
                if (service.currentPlaybackKey != expected || !service.isAudioOnlyPlayback) {
                    error = "Playback switched to another item."
                    ready = false
                    break
                }
                position = player.currentPosition.coerceAtLeast(0L)
                duration = player.duration.coerceAtLeast(0L)
                playing = player.isPlaying
                buffering = player.playbackState == Player.STATE_BUFFERING
                if (player.playerError != null) {
                    error = "Audio could not continue. Retry the track."
                    ready = false
                    break
                }
                if (player.playbackState == Player.STATE_ENDED) {
                    if (repeatMode == 1 || (repeatMode == 2 && queue.isEmpty() && history.isEmpty())) {
                        player.seekTo(0)
                        player.play()
                    }
                    else if (queue.isNotEmpty()) { next(); break }
                    else if (repeatMode == 2 && history.isNotEmpty()) {
                        queue = history.drop(1) + track
                        track = history.first()
                        history = emptyList()
                        break
                    }
                }
                delay(300)
            }
        }
        if (error.isNotBlank()) {
            Column(Modifier.fillMaxSize().systemBarsPadding().padding(24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                TextButton(onClick = { finish() }) { Text("Back") }
                Text(track.title, style = MaterialTheme.typography.titleLarge)
                Text(error, color = MaterialTheme.colorScheme.error)
                if (local != null || track.url.startsWith("https://") || track.url.startsWith("http://"))
                    Button(onClick = { attaching = false; attempt++ }) { Text("Retry") }
                if (MobsterPlaybackRouter.route(track.url) is MobsterPlaybackRouter.Route.OfficialPlayer)
                    OutlinedButton(onClick = {
                        startActivity(Intent(this@MobsterAudioPlayerActivity, VideoPlayerActivity::class.java)
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, track.url)
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, track.title))
                        finish()
                    }) { Text("Watch video") }
            }
        } else if (!ready) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            CircularProgressIndicator()
        } else MusicNowPlayingScreen(
            modifier = Modifier.systemBarsPadding(), title = track.title,
            artist = track.artist.ifBlank { track.uploader.ifBlank { "Mobster Music" } }, artworkUrl = track.thumbnail,
            positionMs = position, durationMs = duration, isPlaying = playing, isBuffering = buffering,
            canGoPrevious = history.isNotEmpty(), canGoNext = queue.isNotEmpty(),
            onPlayPause = { if (player.isPlaying) player.pause() else { if (player.playbackState == Player.STATE_ENDED) player.seekTo(0); player.play() } },
            onPrevious = { history.lastOrNull()?.let { previous -> queue = listOf(track) + queue; track = previous; history = history.dropLast(1) } },
            onNext = { next() }, shuffleEnabled = shuffle, repeatMode = repeatMode,
            onShuffleToggle = { shuffle = !shuffle }, onRepeatCycle = { repeatMode = (repeatMode + 1) % 3 },
            queueItems = queue, onQueueItemClick = { i -> if (i in queue.indices) {
                history = (history + track).takeLast(20); track = queue[i]; queue = queue.filterIndexed { index, _ -> index != i }
            } }, onSeek = { player.seekTo(it) }
        )
    }

    override fun onDestroy() {
        if (bound) unbindService(connection)
        super.onDestroy()
    }
    companion object { const val EXTRA_ATTACH_ACTIVE = "mobster.audio.ATTACH_ACTIVE" }
}
