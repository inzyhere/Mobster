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
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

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
            url = local?.toString() ?: intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_URL).orEmpty(),
            title = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" },
            thumbnail = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL).orEmpty(),
            uploader = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER).orEmpty(),
            platform = intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM).orEmpty(),
            artist = intent.getStringExtra(EXTRA_ARTIST).orEmpty(),
            album = intent.getStringExtra(EXTRA_ALBUM).orEmpty(),
            channelId = intent.getStringExtra(EXTRA_CREATOR_ID).orEmpty()
        )
        if (local == null && !attach && initial.url.isBlank()) { finish(); return }
        val initialQueue = if (MobsterMusicFeedApi.contentId(initial.url) != null)
            MobsterMusicFeedApi.parseQueue(intent.getStringExtra(EXTRA_FEED_QUEUE).orEmpty())
        else if (local == null) parsePlayerQueue(intent.getStringExtra(VideoPlayerActivity.EXTRA_PLAYER_QUEUE_JSON).orEmpty())
            else runCatching {
                val items = org.json.JSONArray(intent.getStringExtra(EXTRA_LOCAL_QUEUE).orEmpty())
                (0 until minOf(items.length(), 100)).mapNotNull { index ->
                    val item = items.optJSONObject(index) ?: return@mapNotNull null
                    val uri = Uri.parse(item.optString("uri"))
                    if (uri.scheme != "content") null else PlayerQueueItem(url = uri.toString(),
                        title = item.optString("title").take(300), platform = "Local")
                }
            }.getOrDefault(emptyList())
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
        val scope = rememberCoroutineScope()
        val owner by MobsterSession.accountId.collectAsState()
        val player = service.player
        val session by service.audioState.collectAsState()
        LaunchedEffect(service) { service.startAudio(initial, initialQueue, local, attach) }
        var position by remember { mutableLongStateOf(0L) }
        var duration by remember { mutableLongStateOf(0L) }
        var playing by remember { mutableStateOf(false) }
        var buffering by remember { mutableStateOf(true) }
        var playbackError by remember { mutableStateOf("") }
        var volume by remember(service) { mutableFloatStateOf(player.volume) }
        var downloadTrack by remember { mutableStateOf<PlayerQueueItem?>(null) }
        LaunchedEffect(service, session?.playbackKey, session?.loading) {
            playbackError = ""
            position = 0L
            duration = 0L
            playing = false
            buffering = true
            val current = session ?: return@LaunchedEffect
            if (current.loading || current.error.isNotBlank()) return@LaunchedEffect
            while (true) {
                if (service.currentPlaybackKey == current.playbackKey && service.isAudioOnlyPlayback) {
                    position = player.currentPosition.coerceAtLeast(0L)
                    duration = player.duration.coerceAtLeast(0L)
                    playing = player.playWhenReady && player.playbackState != Player.STATE_ENDED
                    buffering = player.playbackState == Player.STATE_BUFFERING
                    volume = player.volume
                    playbackError = if (player.playerError != null) "Audio could not continue." else ""
                }
                delay(250)
            }
        }
        val current = session
        val track = current?.track ?: initial
        val downloadAccount by produceState<String?>(null, owner, track.url, current?.localUri, current?.loading) {
            value = null
            val account = owner ?: return@produceState
            if (current == null || current.localUri != null || current.loading ||
                MobsterMusicFeedApi.contentId(track.url) == null) return@produceState
            try {
                if (MobsterMusicFeedApi.canDownload(track.url, account)) value = account
            } catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (_: Exception) { value = null }
        }
        val localMetadata by produceState<LocalMusicMetadata?>(null, current?.localUri) {
            value = null
            val uri = current?.localUri ?: return@produceState
            value = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                readLocalMusicMetadata(this@MobsterAudioPlayerActivity, uri)
            }
        }
        val error = current?.error.orEmpty().ifBlank { playbackError }
        if (error.isNotBlank()) {
            Column(Modifier.fillMaxSize().systemBarsPadding().padding(24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                TextButton(onClick = { finish() }) { Text("Back") }
                Text(track.title, style = MaterialTheme.typography.titleLarge)
                Text(error, color = MaterialTheme.colorScheme.error)
                Button(onClick = { service.retryAudio() }) { Text("Retry") }
                if (current?.queue?.isNotEmpty() == true)
                    TextButton(onClick = { service.selectAudio(0) }) { Text("Next track") }
                if (MobsterPlaybackRouter.route(track.url) is MobsterPlaybackRouter.Route.OfficialPlayer)
                    OutlinedButton(onClick = {
                        startActivity(Intent(this@MobsterAudioPlayerActivity, VideoPlayerActivity::class.java)
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, track.url)
                            .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, track.title))
                        finish()
                    }) { Text("Watch video") }
            }
        } else if (current == null || current.loading) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CircularProgressIndicator()
                TextButton(onClick = { finish() }) { Text("Back") }
            }
        } else MusicNowPlayingScreen(
            modifier = Modifier.systemBarsPadding(), title = localMetadata?.title?.takeIf { it.isNotBlank() } ?: track.title,
            artist = localMetadata?.artist?.takeIf { it.isNotBlank() } ?: track.artist.ifBlank { track.uploader.ifBlank { "Mobster Music" } }, artworkUrl = track.thumbnail,
            localArtwork = localMetadata?.artwork,
            positionMs = position, durationMs = duration, isPlaying = playing, isBuffering = buffering,
            canGoPrevious = current.history.isNotEmpty(), canGoNext = current.queue.isNotEmpty(),
            onPlayPause = { if (player.playWhenReady && player.playbackState != Player.STATE_ENDED) player.pause()
                else { if (player.playbackState == Player.STATE_ENDED) player.seekTo(0L); player.play() } },
            onPrevious = { service.previousAudio() }, onNext = { service.nextAudio() },
            shuffleEnabled = current.shuffle, repeatMode = current.repeatMode,
            onShuffleToggle = { service.toggleAudioShuffle() }, onRepeatCycle = { service.cycleAudioRepeat() },
            queueItems = current.queue, onQueueItemClick = { service.selectAudio(it) }, onSeek = { player.seekTo(it) },
            volume = volume, onVolumeChange = { volume = it; player.volume = it },
            album = localMetadata?.album?.takeIf { it.isNotBlank() } ?: track.album,
            onDownload = if (current.localUri == null && owner != null &&
                downloadAccount == owner && MobsterMusicFeedApi.contentId(track.url) != null) {
                { downloadAccount?.let { account ->
                    scope.launch { NativeMusicDownload.enqueueWithFeedback(this@MobsterAudioPlayerActivity, track, account) }
                } }
            } else if (current.localUri == null &&
                MobsterPlaybackRouter.route(track.url) !is MobsterPlaybackRouter.Route.OfficialPlayer &&
                (track.url.startsWith("https://") || track.url.startsWith("http://"))) {
                { downloadTrack = track }
            } else null,
            onOpenDownloads = {
                startActivity(Intent(this@MobsterAudioPlayerActivity, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                    .putExtra(MainActivity.EXTRA_OPEN_TAB, 3))
                finish()
            }
        )
        downloadTrack?.let { item ->
            DownloadOptionsSheet(url = item.url, mediaTitle = item.title, thumbnailUrl = item.thumbnail,
                headersJson = org.json.JSONObject().put("referer", item.url).toString(),
                audioOnly = true, onDismiss = { downloadTrack = null })
        }
    }

    override fun onDestroy() {
        if (bound) unbindService(connection)
        super.onDestroy()
    }
    companion object {
        const val EXTRA_ATTACH_ACTIVE = "mobster.audio.ATTACH_ACTIVE"
        const val EXTRA_CREATOR_ID = "mobster.audio.CREATOR_ID"
        const val EXTRA_ARTIST = "mobster.audio.ARTIST"
        const val EXTRA_ALBUM = "mobster.audio.ALBUM"
        const val EXTRA_LOCAL_QUEUE = "mobster.audio.LOCAL_QUEUE"
        const val EXTRA_FEED_QUEUE = "mobster.audio.FEED_QUEUE"
    }
}
