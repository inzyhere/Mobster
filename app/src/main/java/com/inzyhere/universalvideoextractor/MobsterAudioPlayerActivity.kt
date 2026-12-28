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
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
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
        val request = parseMobsterAudioStart(intent) ?: run { finish(); return }
        val initial = request.initial
        val initialQueue = request.queue
        val local = request.local
        val attach = request.attach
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
    LaunchedEffect(service) {
        if (startSession) {
            if (!attach) VideoPresentation.close()
            service.startAudio(initial, initialQueue, local, attach)
        }
    }
    var position by remember { mutableLongStateOf(0L) }
    var duration by remember { mutableLongStateOf(0L) }
    var playing by remember { mutableStateOf(false) }
    var buffering by remember { mutableStateOf(true) }
    var playbackError by remember { mutableStateOf("") }
    var volume by remember(service) { mutableFloatStateOf(player.volume) }
    var downloadTrack by remember { mutableStateOf<PlayerQueueItem?>(null) }
    LaunchedEffect(service, session?.timeline?.current?.id, session?.loading) {
        playbackError = ""
        val current = session
        position = current?.recoveryPositionMs ?: 0L
        duration = 0L
        playing = false
        buffering = current?.loading == true
        if (current == null || current.loading || current.error.isNotBlank()) return@LaunchedEffect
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
    val deleteTarget = remember(owner, track.url, track.channelId, current?.localUri) {
        if (owner != null && owner == track.channelId && current?.localUri == null)
            MobsterMusicFeedApi.contentId(track.url)?.let { MobsterOwnerDeleteTarget(it,true) }
                ?: MobsterOwnerDeleteTarget.fromReference(owner,track.channelId,track.url)
        else null
    }
    var deletingTrack by remember(owner,track.url) { mutableStateOf(false) }
    val deletingOwner = owner
    if (deletingTrack && deletingOwner != null && deleteTarget != null)
        MobsterOwnerDeleteDialog(deletingOwner,deleteTarget,onDismiss = { deletingTrack = false },onDeleted = {
            if (service.audioState.value?.track?.url == track.url) {
                service.stopPlayback()
                onMinimize()
            }
        })
    val sleepDeadline by service.sleepTimerDeadline.collectAsState()
    var sleepRemaining by remember { mutableLongStateOf(0L) }
    LaunchedEffect(sleepDeadline) {
        val deadline = sleepDeadline
        if (deadline == null) { sleepRemaining = 0L; return@LaunchedEffect }
        do {
            sleepRemaining = (deadline - android.os.SystemClock.elapsedRealtime()).coerceAtLeast(0L)
            if (sleepRemaining > 0L) delay(1000L)
        } while (sleepRemaining > 0L)
    }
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
    val coverModel = if (current == null || current.feedOwner == owner)
        musicArtworkModel(track.url, track.thumbnail) else null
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
    // The playback service retains its original audio identity. Only social
    // requests use the canonical community reference; never expose local URIs.
    val discussionUrl = if (current == null || current.feedOwner != owner) null
        else musicSocialReference(track.url, current.localUri != null, BuildConfig.MOBSTER_ACCOUNT_API_URL)
    val nativeMusicId = discussionUrl?.takeIf(MobsterCommunityMedia::isReference)?.substringAfterLast('/')
    var discussionOpen by remember(owner, discussionUrl) { mutableStateOf(false) }
    var nativeShareOpen by remember(owner, nativeMusicId) { mutableStateOf(false) }
    val engagement = rememberVideoEngagementCounts(discussionUrl.orEmpty(), discussionUrl != null && nativeMusicId == null, discussionOpen)
    var commentCount by remember(owner, discussionUrl) { mutableStateOf<DiscussionCommentCounts?>(null) }
    var likeCount by remember(owner, discussionUrl) { mutableStateOf<Long?>(null) }
    LaunchedEffect(owner, discussionUrl, engagement) {
        engagement?.let { commentCount = it.comments; likeCount = it.likes }
    }
    var socialReaction by remember(owner, discussionUrl) { mutableStateOf<Pair<Boolean, Boolean>?>(null) }
    var reactionBusy by remember(owner, discussionUrl) { mutableStateOf(false) }
    var reactionRetry by remember(owner, discussionUrl) { mutableIntStateOf(0) }
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    val reactionRevision by MobsterNativeLibrary.reactionChanges.collectAsState()
    val realtime by MobsterRealtime.view.collectAsState()
    val reactionScope = nativeMusicId?.let { MobsterRealtimeScope("reactions", it) }
    MobsterRealtimeLease(owner, reactionScope, discussionUrl != null && !discussionOpen && nativeMusicId != null)
    val nativeSnapshot = realtime.snapshots.entries.firstOrNull {
        it.key.kind == "reactions" && nativeMusicId != null && nativeMusicId in it.key.ids
    }?.value.takeIf { realtime.owner == owner && realtime.online }
    val libraryRevision = realtime.revisions["library"].takeIf { realtime.owner == owner }
    val latestDiscussion by rememberUpdatedState(discussionUrl)
    LaunchedEffect(owner, discussionUrl, reactionRevision, nativeSnapshot, libraryRevision, discussionOpen, resumed, reactionRetry) {
        val account = owner ?: return@LaunchedEffect
        val reference = discussionUrl ?: return@LaunchedEffect
        if (reactionBusy || discussionOpen || !resumed) return@LaunchedEffect
        try {
            val selected = if (nativeMusicId != null) {
                val snapshot = nativeSnapshot?.let { raw ->
                    val rows = runCatching { org.json.JSONObject(raw).getJSONArray("items") }.getOrNull()
                    (0 until (rows?.length() ?: 0)).mapNotNull { rows?.optJSONObject(it) }
                        .firstOrNull { it.optString("postId") == nativeMusicId }
                }
                val post = snapshot ?: MobsterSession.authenticated("GET", "/community/posts/$nativeMusicId", expectedId = account).also {
                    check(it.getString("contentId") == nativeMusicId && it.optString("mediaType") == "audio")
                }
                if (MobsterSession.accountId.value == account && latestDiscussion == reference) {
                    DiscussionCommentCounts.from(post)?.let { commentCount = it }
                    post.optLong("likeCount", -1).takeIf { it >= 0 }?.let { likeCount = it }
                }
                post.getBoolean("liked") to post.getBoolean("disliked")
            } else {
                val state = MobsterNativeLibrary.reactionState(account, reference)
                state.liked to state.disliked
            }
            if (MobsterSession.accountId.value == account && latestDiscussion == reference) socialReaction = selected
        } catch (e: kotlinx.coroutines.CancellationException) { throw e }
        catch (_: Exception) { /* Show only the last confirmed reaction. */ }
    }
    fun reactToMusic(action: String) {
        val reference = discussionUrl
        if (reference == null) {
            feedbackAction(action)
            return
        }
        val account = owner
        if (account == null) {
            android.widget.Toast.makeText(context, "Sign in to react to music.", android.widget.Toast.LENGTH_SHORT).show()
            return
        }
        val selected = socialReaction ?: run {
            reactionRetry++
            android.widget.Toast.makeText(context, "Checking music reaction. Try again shortly.", android.widget.Toast.LENGTH_SHORT).show()
            return
        }
        if (reactionBusy || current?.feedOwner != account || MobsterSession.accountId.value != account) return
        val remove = if (action == "like") selected.first else selected.second
        reactionBusy = true
        scope.launch {
            try {
                val confirmed = if (nativeMusicId != null) {
                    val result = MobsterNativeLibrary.setMusicPostReaction(account, nativeMusicId, if (remove) "none" else action)
                    if (MobsterSession.accountId.value == account && latestDiscussion == reference) likeCount = result.getLong("likeCount")
                    result.getBoolean("liked") to result.getBoolean("disliked")
                } else {
                    val body = org.json.JSONObject().put("url", reference).put("action", if (remove) "remove" else "put")
                    if (!remove) body.put("title", libraryTrack.title.take(300))
                        .put("uploader", libraryTrack.artist.ifBlank { libraryTrack.uploader }.take(200))
                        .put("platform", libraryTrack.platform.take(80))
                    MobsterNativeLibrary.change(account, if (action == "like") "liked" else "disliked", body)
                    val state = MobsterNativeLibrary.reactionState(account, reference)
                    state.liked to state.disliked
                }
                if (MobsterSession.accountId.value == account && latestDiscussion == reference) socialReaction = confirmed
            } catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (_: Exception) {
                if (MobsterSession.accountId.value == account && latestDiscussion == reference)
                    android.widget.Toast.makeText(context, "Could not confirm music reaction. Try again.", android.widget.Toast.LENGTH_SHORT).show()
            } finally { reactionBusy = false }
        }
    }
    val error = current?.error.orEmpty().ifBlank { playbackError }
    val ready = current != null && !current.loading && error.isBlank()
    val attached = current != null && service.currentPlaybackKey == current.playbackKey && service.isAudioOnlyPlayback
    MusicNowPlayingScreen(
        modifier = modifier, onMinimize = onMinimize, headerDrag = headerDrag, title = localMetadata?.title?.takeIf { it.isNotBlank() } ?: track.title,
        artist = localMetadata?.artist?.takeIf { it.isNotBlank() } ?: track.artist.ifBlank { track.uploader.ifBlank { "Mobster Music" } }, artworkUrl = coverModel as? String ?: "",
        localArtwork = (coverModel as? android.graphics.Bitmap) ?: localMetadata?.artwork,
        creatorAction = if (current != null && current.localUri == null && current.feedOwner == owner) ({
            MobsterCreatorFollowAction(track.platform,track.channelId,track.channelUrl,
                track.uploader.ifBlank { track.artist },allowNative=MobsterMusicFeedApi.contentId(track.url)!=null)
        }) else null,
        positionMs = position, durationMs = duration, isPlaying = ready && playing, isBuffering = current == null || current.loading || (ready && buffering),
        canGoPrevious = attached || current?.history?.isNotEmpty() == true,
        canGoNext = current?.queue?.isNotEmpty() == true || (current?.repeatMode == 2 && current.history.isNotEmpty()),
        onPlayPause = { service.toggleAudioPlayback() },
        onPrevious = { service.previousAudio() }, onNext = { service.nextAudio() },
        shuffleEnabled = current?.shuffle ?: false, repeatMode = current?.repeatMode ?: 0,
        onShuffleToggle = { service.toggleAudioShuffle() }, onRepeatCycle = { service.cycleAudioRepeat() },
        queuePast = current?.timeline?.past.orEmpty(), queueItems = current?.timeline?.upcoming.orEmpty(), queueCurrentId = current?.timeline?.current?.id.orEmpty(),
        queueSessionId = current?.timeline?.sessionId.orEmpty(),
        onQueueItemClick = service::selectAudioOccurrence, onQueueMove = service::moveAudioOccurrence,
        onQueueRemove = service::removeAudioOccurrence, onQueueUndo = service::undoAudioRemoval,
        onSeek = { if (ready && attached) player.seekTo(it) },
        volume = volume, onVolumeChange = { volume = it; player.volume = it },
        album = localMetadata?.album?.takeIf { it.isNotBlank() } ?: track.album,
        sourceLabel = if (current?.localUri != null) "Offline music" else track.platform,
        playbackReady = ready, playbackError = error,
        sleepRemainingMs = sleepRemaining, onSetSleepTimer = service::setSleepTimer, onClearSleepTimer = service::clearSleepTimer,
        onOpenCreator = if (current != null && current.feedOwner == owner &&
            MobsterMusicFeedApi.contentId(track.url) != null && track.channelId.isNotBlank()) ({
                onMinimize()
                MobsterMusicNavigation.openCreator(context, owner, track.channelId, track.artist.ifBlank { track.uploader })
            }) else null,
        onShare = if (owner != null && nativeMusicId != null) ({ nativeShareOpen = true })
        else if (current != null && current.feedOwner == owner && track.url.startsWith("https://") &&
            MobsterSavedMusic.canStore(track.url) &&
            MobsterPlaybackRouter.route(track.url) is MobsterPlaybackRouter.Route.ResolveProvider) ({
            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, track.url)
            runCatching { context.startActivity(Intent.createChooser(send, "Share track source")) }
        }) else null,
        onRetry = if (error == NativePlaybackAccess.MESSAGE) null else ({ service.retryAudio() }),
        liked = if (discussionUrl != null) socialReaction?.first == true else feedback.liked,
        disliked = if (discussionUrl != null) socialReaction?.second == true else feedback.disliked,
        saved = feedback.saved,
        socialLikes = likeCount, socialComments = commentCount,
        reactionEnabled = discussionUrl == null || !reactionBusy,
        onDelete = if (deleteTarget != null && current != null) ({ deletingTrack = true }) else null,
        onComments = if (discussionUrl != null) ({ discussionOpen = true }) else null,
        onLike = if (current != null && MobsterSavedMusic.canStore(libraryTrack.url)) ({ reactToMusic("like") }) else null,
        onDislike = if (current != null && MobsterSavedMusic.canStore(libraryTrack.url)) ({ reactToMusic("dislike") }) else null,
        onSave = if (current != null && MobsterSavedMusic.canStore(libraryTrack.url)) ({ feedbackAction("save") }) else null,
        onDownload = if (ready && current?.localUri == null && owner != null &&
            downloadAccount == owner && MobsterMusicFeedApi.contentId(track.url) != null) {
            { downloadAccount?.let { account ->
                scope.launch { NativeMusicDownload.enqueueWithFeedback(context, track, account) }
            } }
        } else if (ready && current?.localUri == null &&
            !NativePlaybackAccess.requiresAuthorizedStream(track.url) &&
            (track.url.startsWith("https://") || track.url.startsWith("http://"))) {
            { downloadTrack = track }
        } else null
    )
    val shareOwner=owner
    if (nativeShareOpen && shareOwner != null && nativeMusicId != null)
        MobsterNativeShareSheet(shareOwner, nativeMusicId, track.title) { nativeShareOpen = false }
    if (discussionOpen && discussionUrl != null) MobsterDiscussionSheet(
        discussionUrl, onCount = { commentCount = it }, onDismiss = { discussionOpen = false })
    downloadTrack?.let { item ->
        DownloadOptionsSheet(url = item.url, mediaTitle = item.title, thumbnailUrl = item.thumbnail,
            headersJson = org.json.JSONObject().put("referer", item.url).toString(),
            audioOnly = true, onDismiss = { downloadTrack = null })
    }
}

