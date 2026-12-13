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
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.graphics.graphicsLayer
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
                val colors = MaterialTheme.colorScheme
                SideEffect {
                    window.statusBarColor = colors.background.toArgb()
                    window.navigationBarColor = colors.background.toArgb()
                    val controller = androidx.core.view.WindowCompat.getInsetsController(window, window.decorView)
                    val light = colors.background.luminance() > .5f
                    controller.isAppearanceLightStatusBars = light
                    controller.isAppearanceLightNavigationBars = light
                }
                val active = binder
                if (active == null) Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    if (bound) CircularProgressIndicator() else Text("Audio service unavailable.")
                } else Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    val motion = rememberMobsterPlayerMotion(active, initiallyExpanded = true)
                    BoxWithConstraints(Modifier.fillMaxSize()) {
                        val travel = with(LocalDensity.current) { maxHeight.toPx() }.coerceAtLeast(1f)
                        val minimize = { motion.settle(false) { finish() } }
                        androidx.activity.compose.BackHandler { minimize() }
                        Box(Modifier.fillMaxSize().graphicsLayer {
                            translationY = (1f - motion.progress) * size.height
                        }) {
                            MobsterAudioContent(active, initial, initialQueue, local, attach,
                                modifier = Modifier.systemBarsPadding(), onMinimize = minimize,
                                headerDrag = Modifier.mobsterPlayerDrag(motion, travel, onCollapsed = { finish() }))
                        }
                    }
                }
            }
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


@androidx.annotation.OptIn(UnstableApi::class)
@Composable
internal fun MobsterAudioContent(service: MobsterPlaybackService.LocalBinder, initial: PlayerQueueItem,
                        initialQueue: List<PlayerQueueItem> = emptyList(), local: Uri? = null, attach: Boolean = true,
                        startSession: Boolean = true, modifier: Modifier = Modifier,
                        onMinimize: () -> Unit, headerDrag: Modifier = Modifier) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val owner by MobsterSession.accountId.collectAsState()
    val player = service.player
    val session by service.audioState.collectAsState()
    LaunchedEffect(service) { if (startSession) service.startAudio(initial, initialQueue, local, attach) }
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
            readLocalMusicMetadata(context, uri)
        }
    }
    val savedOwner = rememberMusicLibraryOwner()
    val revision by MobsterSavedMusic.changes.collectAsState()
    val libraryTrack = track.copy(
        title = localMetadata?.title?.takeIf { it.isNotBlank() } ?: track.title,
        artist = localMetadata?.artist?.takeIf { it.isNotBlank() } ?: track.artist)
    val feedback = remember(savedOwner, revision, libraryTrack.url) {
        MobsterSavedMusic.feedback(context, savedOwner, libraryTrack.url)
    }
    fun feedbackAction(action: String) {
        if (current == null || current.feedOwner != MobsterSession.accountId.value ||
            !MobsterSavedMusic.canStore(libraryTrack.url)) return
        val next = MobsterSavedMusic.toggle(context, savedOwner, libraryTrack, action)
        if (MobsterMusicFeedApi.contentId(libraryTrack.url) != null) scope.launch {
            val events = when (action) {
                "like" -> listOf(if (next.liked) "like" else "unlike")
                "save" -> listOf(if (next.saved) "save" else "unsave")
                "dislike" -> if (feedback.liked) listOf("unlike") else emptyList()
                else -> emptyList()
            }
            for (event in events) {
                try { MobsterMusicFeedApi.event(libraryTrack.url, event, owner = owner) }
                catch (e: kotlinx.coroutines.CancellationException) { throw e }
                catch (_: Exception) { /* local library remains available */ }
            }
        } else if (libraryTrack.url.startsWith("https://") || libraryTrack.url.startsWith("http://")) {
            val enabled = when (action) { "like" -> next.liked; "dislike" -> next.disliked; else -> next.saved }
            FeedEngagement.record(context,
                if (enabled) action else "un" + action, libraryTrack.url, libraryTrack.title,
                libraryTrack.artist.ifBlank { libraryTrack.uploader }, libraryTrack.platform,
                surface = "music", thumbnail = libraryTrack.thumbnail)
        }
    }
    val error = current?.error.orEmpty().ifBlank { playbackError }
    val ready = current != null && !current.loading && error.isBlank()
    MusicNowPlayingScreen(
        modifier = modifier, onMinimize = onMinimize, headerDrag = headerDrag, title = localMetadata?.title?.takeIf { it.isNotBlank() } ?: track.title,
        artist = localMetadata?.artist?.takeIf { it.isNotBlank() } ?: track.artist.ifBlank { track.uploader.ifBlank { "Mobster Music" } }, artworkUrl = track.thumbnail,
        localArtwork = localMetadata?.artwork,
        positionMs = position, durationMs = duration, isPlaying = ready && playing, isBuffering = current == null || current.loading || (ready && buffering),
        canGoPrevious = ready && current?.history?.isNotEmpty() == true, canGoNext = current?.queue?.isNotEmpty() == true,
        onPlayPause = { if (!ready) Unit else if (player.playWhenReady && player.playbackState != Player.STATE_ENDED) player.pause()
            else { if (player.playbackState == Player.STATE_ENDED) player.seekTo(0L); player.play() } },
        onPrevious = { service.previousAudio() }, onNext = { service.nextAudio() },
        shuffleEnabled = current?.shuffle ?: false, repeatMode = current?.repeatMode ?: 0,
        onShuffleToggle = { service.toggleAudioShuffle() }, onRepeatCycle = { service.cycleAudioRepeat() },
        queueItems = current?.queue.orEmpty(), onQueueItemClick = { service.selectAudio(it) }, onSeek = { if (ready) player.seekTo(it) },
        volume = volume, onVolumeChange = { volume = it; player.volume = it },
        album = localMetadata?.album?.takeIf { it.isNotBlank() } ?: track.album,
        playbackReady = ready, playbackError = error,
        onRetry = { service.retryAudio() },
        liked = feedback.liked, disliked = feedback.disliked, saved = feedback.saved,
        onLike = if (current != null && MobsterSavedMusic.canStore(libraryTrack.url)) ({ feedbackAction("like") }) else null,
        onDislike = if (current != null && MobsterSavedMusic.canStore(libraryTrack.url)) ({ feedbackAction("dislike") }) else null,
        onSave = if (current != null && MobsterSavedMusic.canStore(libraryTrack.url)) ({ feedbackAction("save") }) else null,
        onDownload = if (ready && current?.localUri == null && owner != null &&
            downloadAccount == owner && MobsterMusicFeedApi.contentId(track.url) != null) {
            { downloadAccount?.let { account ->
                scope.launch { NativeMusicDownload.enqueueWithFeedback(context, track, account) }
            } }
        } else if (ready && current?.localUri == null &&
            MobsterPlaybackRouter.route(track.url) !is MobsterPlaybackRouter.Route.OfficialPlayer &&
            (track.url.startsWith("https://") || track.url.startsWith("http://"))) {
            { downloadTrack = track }
        } else null,
        onOpenDownloads = {
            context.startActivity(Intent(context, MainActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .putExtra(MainActivity.EXTRA_OPEN_TAB, 3))
            onMinimize()
        }
    )
    downloadTrack?.let { item ->
        DownloadOptionsSheet(url = item.url, mediaTitle = item.title, thumbnailUrl = item.thumbnail,
            headersJson = org.json.JSONObject().put("referer", item.url).toString(),
            audioOnly = true, onDismiss = { downloadTrack = null })
    }
}

