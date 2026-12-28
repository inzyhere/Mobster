@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.inzyhere.universalvideoextractor

import androidx.lifecycle.withResumed
import androidx.lifecycle.compose.LocalLifecycleOwner
import android.util.TypedValue
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.os.IBinder
import android.os.SystemClock
import android.view.View
import android.net.Uri
import android.view.MotionEvent
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.material3.Switch
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.boundsInWindow
import org.json.JSONArray
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.ChatBubbleOutline
import androidx.compose.material.icons.outlined.Fullscreen
import androidx.compose.material.icons.outlined.FullscreenExit
import androidx.compose.material.icons.outlined.ClosedCaption
import androidx.compose.material.icons.outlined.VolumeOff
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.produceState
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.TextButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.zIndex
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.border
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import kotlin.math.roundToInt
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import androidx.media3.ui.CaptionStyleCompat
import androidx.media3.ui.TrackSelectionDialogBuilder
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs
import org.json.JSONObject

internal object VideoRequest {
    const val ACTION = "com.inzyhere.mobster.WATCH"
    const val EXTRA_PLAYER_URL = "com.inzyhere.mobster.PLAYER_URL"
    const val EXTRA_PLAYER_TITLE = "com.inzyhere.mobster.PLAYER_TITLE"
    const val EXTRA_PLAYER_THUMBNAIL = "com.inzyhere.mobster.PLAYER_THUMBNAIL"
    const val EXTRA_PLAYER_UPLOADER = "com.inzyhere.mobster.PLAYER_UPLOADER"
    const val EXTRA_PLAYER_PLATFORM = "com.inzyhere.mobster.PLAYER_PLATFORM"
    const val EXTRA_PLAYER_CHANNEL_ID = "com.inzyhere.mobster.PLAYER_CHANNEL_ID"
    const val EXTRA_PLAYER_CHANNEL_URL = "com.inzyhere.mobster.PLAYER_CHANNEL_URL"
    const val EXTRA_PLAYER_CREATOR_AVATAR = "com.inzyhere.mobster.PLAYER_CREATOR_AVATAR"
    const val EXTRA_PLAYER_IS_SHORT = "com.inzyhere.mobster.PLAYER_IS_SHORT"
    const val EXTRA_PLAYER_DURATION_SECONDS = "com.inzyhere.mobster.PLAYER_DURATION_SECONDS"
    const val EXTRA_NATIVE_SINGLE_VIDEO = "com.inzyhere.mobster.NATIVE_SINGLE_VIDEO"
    const val EXTRA_PLAYER_HEADERS = "com.inzyhere.mobster.PLAYER_HEADERS"
    const val EXTRA_PLAYER_SURFACE = "com.inzyhere.mobster.PLAYER_SURFACE"
    const val EXTRA_PLAYER_QUEUE_JSON = "com.inzyhere.mobster.PLAYER_QUEUE_JSON"
    const val EXTRA_RETURN_TO_PLAYLIST = "com.inzyhere.mobster.RETURN_TO_PLAYLIST"
    const val EXTRA_OFFLINE_PLAYLIST_ID = "com.inzyhere.mobster.OFFLINE_PLAYLIST_ID"
    const val EXTRA_OFFLINE_PLAYLIST_POSITION = "com.inzyhere.mobster.OFFLINE_PLAYLIST_POSITION"
    const val EXTRA_PLAYER_CONTENT_CONTEXT = "com.inzyhere.mobster.PLAYER_CONTENT_CONTEXT"
    const val EXTRA_START_FULLSCREEN = "com.inzyhere.mobster.START_FULLSCREEN"
    const val EXTRA_START_COMPACT = "com.inzyhere.mobster.START_COMPACT"
    const val EXTRA_START_POSITION_MS = "com.inzyhere.mobster.START_POSITION_MS"
    const val EXTRA_ATTACH_ACTIVE_VIDEO = "com.inzyhere.mobster.ATTACH_ACTIVE_VIDEO"
    const val EXTRA_MOBSTER_LIVE_STREAM_ID = "com.inzyhere.mobster.LIVE_STREAM_ID"
    const val EXTRA_MOBSTER_LIVE_PROVIDER = "com.inzyhere.mobster.LIVE_PROVIDER"
    const val EXTRA_MOBSTER_LIVE_PROVIDER_STREAM_ID = "com.inzyhere.mobster.LIVE_PROVIDER_STREAM_ID"

    @Composable
    fun Render(intent: Intent, close: () -> Unit) {
        val context = LocalContext.current
        val url = intent.getStringExtra(EXTRA_PLAYER_URL).orEmpty()
        val title = intent.getStringExtra(EXTRA_PLAYER_TITLE).orEmpty().ifBlank { "Now playing" }
        val requestHeadersJson = intent.getStringExtra(EXTRA_PLAYER_HEADERS).orEmpty()
        val contentContext = CatalogContentContext.fromJsonString(
            intent.getStringExtra(EXTRA_PLAYER_CONTENT_CONTEXT).orEmpty()
        )
        val channelId = intent.getStringExtra(EXTRA_PLAYER_CHANNEL_ID).orEmpty().take(128)
        val channelUrl = intent.getStringExtra(EXTRA_PLAYER_CHANNEL_URL).orEmpty()
            .takeIf(::isValidPlayerUrl).orEmpty()
        val mobsterLiveStreamId = intent.getStringExtra(EXTRA_MOBSTER_LIVE_STREAM_ID)
            ?.takeIf { Regex("[A-Za-z0-9_-]{1,160}").matches(it) }
        val mobsterLiveProvider = intent.getStringExtra(EXTRA_MOBSTER_LIVE_PROVIDER)
            ?.trim()?.lowercase()
            ?.takeIf { Regex("[a-z0-9._-]{1,80}").matches(it) }
        val mobsterLiveProviderStreamId = intent.getStringExtra(EXTRA_MOBSTER_LIVE_PROVIDER_STREAM_ID)
            ?.trim()?.takeIf { it.isNotEmpty() && it.length <= 2048 }
        val recommendationSurface = intent.getStringExtra(EXTRA_PLAYER_SURFACE)
            ?.takeIf { it in setOf("home", "search", "videos", "shorts", "live", "downloads", "playlist") } ?: "home"
        val offlineGroupId = intent.getStringExtra(EXTRA_OFFLINE_PLAYLIST_ID)
        val offlinePosition = intent.getIntExtra(EXTRA_OFFLINE_PLAYLIST_POSITION, 0)
        val offlinePlanState = androidx.compose.runtime.key(offlineGroupId, offlinePosition, url) {
            val state by produceState<Pair<Boolean, MobsterOfflinePlaylistIndex.PlaybackPlan?>>(false to null) {
                value = true to if (offlineGroupId != null && offlinePosition > 0) withContext(Dispatchers.IO) {
                    MobsterOfflinePlaylistIndex.playbackPlan(context, offlineGroupId, offlinePosition, Uri.parse(url))
                } else null
            }
            state
        }
        val offlinePlan = offlinePlanState.second
        if (offlineGroupId != null && offlinePlan == null) {
            Column(Modifier.fillMaxSize().padding(MobsterSpacing.md), verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally) {
                if (!offlinePlanState.first) androidx.compose.material3.CircularProgressIndicator()
                else {
                    Text("This playlist video is unavailable offline.")
                    TextButton(onClick = close) { Text("Back") }
                }
            }
            return
        }
        val upNext = parsePlayerQueue(intent.getStringExtra(EXTRA_PLAYER_QUEUE_JSON).orEmpty())
        val startPositionMs = intent.getLongExtra(EXTRA_START_POSITION_MS, 0L).coerceAtLeast(0L)

        var historyRecorded by remember(intent) { mutableStateOf(false) }
        val historyEntry = WatchHistoryEntry(
            url = url,
            title = title,
            thumbnail = intent.getStringExtra(EXTRA_PLAYER_THUMBNAIL).orEmpty(),
            uploader = intent.getStringExtra(EXTRA_PLAYER_UPLOADER).orEmpty(),
            platform = intent.getStringExtra(EXTRA_PLAYER_PLATFORM).orEmpty().ifBlank { "Video" }
        )
        androidx.compose.runtime.key(offlineGroupId, offlinePosition) {
        PlayerScreen(
            url = url,
            title = title,
            thumbnail = historyEntry.thumbnail,
            requestHeadersJson = requestHeadersJson,
            contentContext = contentContext,
            uploader = historyEntry.uploader,
            platform = historyEntry.platform,
            channelId = channelId,
            channelUrl = channelUrl,
            creatorAvatar = validatedPlaybackAvatar(intent.getStringExtra(EXTRA_PLAYER_CREATOR_AVATAR)),
            recommendationSurface = recommendationSurface,
            liveStreamId = mobsterLiveStreamId,
            liveProvider = mobsterLiveProvider,
            liveProviderStreamId = mobsterLiveProviderStreamId,
            upNext = upNext,
            startPositionMs = startPositionMs,
            returnToPlaylist = intent.getBooleanExtra(EXTRA_RETURN_TO_PLAYLIST, false) || offlinePlan != null,
            offlinePlan = offlinePlan,
            attachActiveVideo = intent.getBooleanExtra(EXTRA_ATTACH_ACTIVE_VIDEO, false),
            startFullscreen = intent.getBooleanExtra(EXTRA_START_FULLSCREEN, false),
            startCompact = intent.getBooleanExtra(EXTRA_START_COMPACT, false),
            onBack = close,
            onPlaybackStarted = {
                if (!historyRecorded) {
                    if (offlinePlan != null)
                        MobsterOfflinePlaylistIndex.markPlayed(context, offlinePlan.groupId, offlinePlan.current.position)
                    else if (isValidPlayerUrl(url)) WatchHistoryStore.record(context, historyEntry)
                    historyRecorded = true
                }
            },
        )
        }
    }
}

/**
 * PlayerView is a display surface here; Compose owns feed scrolling and
 * overlays own playback controls. Do not let the native view capture swipes.
 */
private class SwipeThroughMediaPlayerView(context: Context) : PlayerView(context) {
    init {
        useController = false
        isClickable = false
        isFocusable = false
        isFocusableInTouchMode = false
    }

    // This PlayerView is display-only in the feed. Compose owns gestures and
    // controls; never let the native playback surface become the touch target
    // that blocks the parent LazyColumn while autoplay is active.
    override fun onInterceptTouchEvent(event: MotionEvent): Boolean = false

    override fun dispatchTouchEvent(event: MotionEvent): Boolean = false

    override fun onTouchEvent(event: MotionEvent): Boolean = false
}

internal data class PlayerQueueItem(
    val url: String,
    val title: String,
    val thumbnail: String = "",
    val uploader: String = "",
    val platform: String = "",
    val channelId: String = "",
    val channelUrl: String = "",
    val contentContext: CatalogContentContext? = null,
    val artist: String = "",
    val album: String = "",
    val genre: String = "",
    // Transient account-bound hint only; never a download credential.
    val nativeDownloadAccount: String? = null,
    val creatorAvatar: String = "",
    val isShort: Boolean? = null,
    val durationSeconds: Int = 0
)

internal fun encodePlayerQueue(items: List<PlayerQueueItem>): String =
    JSONArray().apply {
        items.asSequence()
            .filter { isValidPlayerUrl(it.url) }
            .distinctBy { it.url }
            .take(20)
            .forEach { item ->
                put(
                    JSONObject()
                        .put("url", item.url.take(2048))
                        .put("title", item.title.take(300))
                        .put("thumbnail", item.thumbnail.take(2048))
                        .put("uploader", item.uploader.take(160))
                        .put("platform", item.platform.take(80))
                        .put("channelId", item.channelId.take(128))
                        .put("channelUrl", item.channelUrl.take(2048))
                        .put("creatorAvatar", validatedPlaybackAvatar(item.creatorAvatar))
                        .put("isShort", item.isShort)
                        .put("durationSeconds", item.durationSeconds.coerceAtLeast(0))
                        .put("artist", item.artist.take(160))
                        .put("album", item.album.take(160))
                        .put("genre", item.genre.take(80))
                        .put("contentContext", item.contentContext?.toJson())
                )
            }
    }.toString()

internal fun parsePlayerQueue(raw: String): List<PlayerQueueItem> {
    if (raw.isBlank() || raw.length > 100_000) return emptyList()
    val array = runCatching { JSONArray(raw) }.getOrNull() ?: return emptyList()
    return buildList {
        for (index in 0 until minOf(array.length(), 20)) {
            val item = array.optJSONObject(index) ?: continue
            val url = item.optString("url").take(2048)
            if (!isValidPlayerUrl(url)) continue
            add(
                PlayerQueueItem(
                    url = url,
                    title = item.optString("title", "Video").take(300).ifBlank { "Video" },
                    thumbnail = item.optString("thumbnail").take(2048),
                    uploader = item.optString("uploader").take(160),
                    platform = item.optString("platform").take(80),
                    channelId = item.optString("channelId").take(128),
                    channelUrl = item.optString("channelUrl").take(2048),
                    contentContext = CatalogContentContext.fromJson(item.optJSONObject("contentContext")),
                    artist = item.optString("artist").take(160),
                    album = item.optString("album").take(160),
                    genre = item.optString("genre").take(80),
                    creatorAvatar = validatedPlaybackAvatar(item.optString("creatorAvatar")),
                    isShort = item.opt("isShort") as? Boolean,
                    durationSeconds = item.optInt("durationSeconds").coerceAtLeast(0)
                )
            )
        }
    }.distinctBy { it.url }
}

@Composable
private fun PlayerScreen(
    url: String,
    title: String,
    thumbnail: String,
    requestHeadersJson: String,
    contentContext: CatalogContentContext?,
    uploader: String,
    platform: String,
    channelId: String,
    channelUrl: String,
    creatorAvatar: String,
    recommendationSurface: String,
    liveStreamId: String?,
    liveProvider: String?,
    liveProviderStreamId: String?,
    upNext: List<PlayerQueueItem>,
    startPositionMs: Long,
    returnToPlaylist: Boolean,
    offlinePlan: MobsterOfflinePlaylistIndex.PlaybackPlan?,
    attachActiveVideo: Boolean,
    startFullscreen: Boolean,
    startCompact: Boolean,
    onBack: () -> Unit,
    onPlaybackStarted: () -> Unit,
) {
    val context = LocalContext.current
    val youtubeId = officialYouTubeId(url, contentContext)
    val nativeUnavailable = NativePlaybackAccess.requiresAuthorizedStream(url)
    var youtubeOpened by remember(url) { mutableStateOf(false) }
    var showDownloadOptions by remember(url) { mutableStateOf(false) }
    var fullscreen by remember(url, startFullscreen, startCompact) {
        mutableStateOf(startFullscreen && youtubeId == null)
    }
    var ended by remember(url, contentContext) { mutableStateOf(false) }
    var endSuggestionDismissed by remember(url, contentContext) { mutableStateOf(false) }
    val suppressionOwner by MobsterSession.accountId.collectAsState()
    var hiddenCreators by remember(url, suppressionOwner) { mutableStateOf(FeedEngagement.hiddenCreators(context)) }
    var recommendationItems by remember(url, suppressionOwner, returnToPlaylist) { mutableStateOf(upNext.filter {
        isValidPlayerUrl(it.url) && !NativePlaybackAccess.playbackUnavailable(it.url) &&
            (returnToPlaylist || !isCreatorSuppressed(hiddenCreators, it.platform, it.uploader, it.channelId)) && MobsterFeedIdentity.key(it.url) != MobsterFeedIdentity.key(url)
    }.distinctBy { MobsterFeedIdentity.key(it.url) }) }
    val suppressionRevision by MobsterCreatorSuppression.changes.collectAsState()
    LaunchedEffect(url, suppressionOwner) {
        suppressionOwner?.let { MobsterCreatorSuppression.refresh(context, it) }
    }
    LaunchedEffect(url, suppressionOwner, suppressionRevision, returnToPlaylist) {
        if (MobsterSession.accountId.value == suppressionOwner) {
            hiddenCreators = FeedEngagement.hiddenCreators(context)
            if (!returnToPlaylist) recommendationItems = recommendationItems.filterNot {
                isCreatorSuppressed(hiddenCreators, it.platform, it.uploader, it.channelId)
            }
        }
    }
    var recommendationsLoading by remember(url) { mutableStateOf(false) }
    var recommendationsExhausted by remember(url) { mutableStateOf(false) }
    var localRecommendationPage by remember(url) { mutableIntStateOf(0) }
    var recommendationContinuation by remember(url) { mutableStateOf("{}") }
    var recommendationExplore by remember(url) { mutableStateOf(false) }
    var recommendationEmptyPages by remember(url) { mutableIntStateOf(0) }
    var recommendationFailure by remember(url) { mutableStateOf(false) }
    val motion = rememberMobsterPlayerMotion(Triple(url, startCompact, startFullscreen),
        initiallyExpanded = startFullscreen || !startCompact)
    val expansion = motion.progress
    var sourceAspect by remember(url, contentContext) { mutableFloatStateOf(16f / 9f) }
    var layoutAspect by remember(url, contentContext) { mutableFloatStateOf(16f / 9f) }
    LaunchedEffect(sourceAspect, motion.dragging) {
        if (!motion.dragging) layoutAspect = sourceAspect
    }
    val recommendationScrollState = androidx.compose.runtime.key(url) { rememberLazyListState() }
    var description by remember(url) { mutableStateOf("") }
    var descriptionExpanded by remember(url) { mutableStateOf(false) }
    var watchCommentsOpen by remember(url) { mutableStateOf(false) }
    val watchEngagement = rememberVideoEngagementCounts(url, liveStreamId.isNullOrBlank(), watchCommentsOpen)
    val watchCountOwner by MobsterSession.accountId.collectAsState()
    var watchDiscussionCount by remember(watchCountOwner, url) { mutableStateOf<DiscussionCommentCounts?>(null) }
    LaunchedEffect(watchEngagement?.comments) {
        if (!watchCommentsOpen) watchEngagement?.comments?.let { watchDiscussionCount = it }
    }
    val nativeLibraryOwner by MobsterSession.accountId.collectAsState()
    var nativeShareOpen by remember(url,nativeLibraryOwner) { mutableStateOf(false) }
    val nativePostForShare = url.takeIf(MobsterCommunityMedia::isReference)?.substringAfterLast('/')
    val nativeLibraryRevision by MobsterNativeLibrary.changes.collectAsState()
    var liked by remember(url, nativeLibraryOwner) { mutableStateOf(FeedEngagement.isLiked(context, url)) }
    var disliked by remember(url, nativeLibraryOwner) { mutableStateOf(FeedEngagement.isDisliked(context, url)) }
    var saved by remember(url, nativeLibraryOwner) { mutableStateOf(FeedEngagement.isSaved(context, url)) }
    LaunchedEffect(url, nativeLibraryOwner, nativeLibraryRevision) {
        if (!isValidPlayerUrl(url)) return@LaunchedEffect
        val id = nativeLibraryOwner ?: return@LaunchedEffect
        try {
            val state = MobsterNativeLibrary.reactionState(id, url)
            if (MobsterSession.accountId.value == id) {
                liked = state.liked
                disliked = state.disliked
                saved = state.saved
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) { throw cancelled }
        catch (_: Exception) { /* Leave the last confirmed state unchanged. */ }
    }
    val playerPreferences = remember(context) {
        context.getSharedPreferences("mobster_player", Context.MODE_PRIVATE)
    }
    val autoplayPreference = if (offlinePlan != null) "offline_playlist_autoplay" else "autoplay_next"
    var autoplayNext by remember(url, autoplayPreference) {
        mutableStateOf(playerPreferences.getBoolean(autoplayPreference, offlinePlan != null))
    }
    var nextNavigationStarted by remember(url) { mutableStateOf(false) }
    val actionScope = rememberCoroutineScope()
    val ownedNativeDownload = MobsterCommunityMedia.isReference(url) &&
        nativeLibraryOwner != null && nativeLibraryOwner == channelId
    val downloadUnavailableReason = when {
        youtubeId != null -> "Download unavailable for embedded YouTube video."
        nativeUnavailable -> "Download unavailable: no authorized native stream for this source."
        !liveStreamId.isNullOrBlank() -> "Download unavailable for live streams."
        !isValidPlayerUrl(url) -> "This source cannot be downloaded."
        MobsterCommunityMedia.isReference(url) && !ownedNativeDownload ->
            "Download unavailable: only the owner can save this Mobster media."
        else -> null
    }
    fun requestVideoDownload() {
        if (downloadUnavailableReason != null) {
            Toast.makeText(context, downloadUnavailableReason, Toast.LENGTH_SHORT).show()
            return
        }
        if (!MobsterCommunityMedia.isReference(url)) {
            showDownloadOptions = true
        } else if (ownedNativeDownload) {
            val owner = nativeLibraryOwner ?: return
            actionScope.launch {
                NativeMusicDownload.enqueueWithFeedback(context, PlayerQueueItem(url, title), owner)
            }
        }
    }
    fun launchQueuedVideo(item: PlayerQueueItem, remaining: List<PlayerQueueItem>) {
        if (nextNavigationStarted || NativePlaybackAccess.playbackUnavailable(item.url)) return
        val hidden = FeedEngagement.hiddenCreators(context)
        if (!returnToPlaylist && isCreatorSuppressed(hidden, item.platform, item.uploader, item.channelId)) return
        nextNavigationStarted = true
        val nextIntent = Intent(VideoRequest.ACTION).apply {
            putExtra(VideoRequest.EXTRA_PLAYER_URL, item.url)
            putExtra(VideoRequest.EXTRA_PLAYER_TITLE, item.title)
            putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, item.thumbnail)
            putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, item.uploader)
            putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, item.platform)
            putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID, item.channelId)
            putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL, item.channelUrl)
            putExtra(VideoRequest.EXTRA_PLAYER_CREATOR_AVATAR, item.creatorAvatar)
            item.isShort?.let { putExtra(VideoRequest.EXTRA_PLAYER_IS_SHORT, it) }
            putExtra(VideoRequest.EXTRA_PLAYER_DURATION_SECONDS, item.durationSeconds)
            item.contentContext?.let {
                putExtra(VideoRequest.EXTRA_PLAYER_CONTENT_CONTEXT, it.toJson().toString())
            }
            putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, recommendationSurface)
            putExtra(VideoRequest.EXTRA_RETURN_TO_PLAYLIST, returnToPlaylist)
            putExtra(VideoRequest.EXTRA_START_FULLSCREEN, fullscreen)
            putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON, encodePlayerQueue(if (returnToPlaylist) remaining else remaining.filterNot {
                isCreatorSuppressed(hidden, it.platform, it.uploader, it.channelId)
            }))
        }
        runCatching {
            VideoPresentation.open(context, nextIntent)
        }.onFailure {
            nextNavigationStarted = false
            Toast.makeText(context, "Couldn't open the next video.", Toast.LENGTH_SHORT).show()
        }
    }

    fun launchOfflineEntry(entry: MobsterOfflinePlaylistIndex.Entry) {
        val plan = offlinePlan ?: return
        val uri = entry.uri ?: return
        if (nextNavigationStarted || entry.position <= plan.current.position) return
        nextNavigationStarted = true
        val intent = Intent(VideoRequest.ACTION)
            .putExtra(VideoRequest.EXTRA_PLAYER_URL, uri.toString())
            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, entry.title)
            .putExtra(VideoRequest.EXTRA_PLAYER_SURFACE, "downloads")
            .putExtra(VideoRequest.EXTRA_RETURN_TO_PLAYLIST, true)
            .putExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_ID, plan.groupId)
            .putExtra(VideoRequest.EXTRA_OFFLINE_PLAYLIST_POSITION, entry.position)
            .putExtra(VideoRequest.EXTRA_START_FULLSCREEN, fullscreen)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        runCatching { VideoPresentation.open(context, intent) }.onFailure {
            nextNavigationStarted = false
            Toast.makeText(context, "Couldn't open the next playlist video.", Toast.LENGTH_SHORT).show()
        }
    }

    fun advanceQueue() {
        if (!autoplayNext) return
        if (offlinePlan != null) {
            offlinePlan.upcoming.firstOrNull()?.let(::launchOfflineEntry)
            return
        }
        val hidden = FeedEngagement.hiddenCreators(context)
        val eligible = if (returnToPlaylist) recommendationItems else recommendationItems.filterNot {
            isCreatorSuppressed(hidden, it.platform, it.uploader, it.channelId)
        }
        eligible.firstOrNull()?.let { launchQueuedVideo(it, eligible.drop(1)) }
    }

    suspend fun rankPlayerRecommendations(items: List<PlayerQueueItem>): List<PlayerQueueItem> =
        withContext(Dispatchers.IO) {
            val profile = FeedEngagement.profile(context).put("active_query", title)
            val blocked = profile.optJSONArray("blocked_urls")
            val blockedUrls = buildSet {
                if (blocked != null) for (index in 0 until blocked.length()) {
                    blocked.optString(index).takeIf { it.isNotBlank() }?.let { add(it) }
                }
            }
            val blockedKeys = blockedUrls.mapTo(HashSet()) { MobsterFeedIdentity.key(it) }
            val currentKey = MobsterFeedIdentity.key(url)
            val currentHiddenCreators = FeedEngagement.hiddenCreators(context)
            val eligible = items.filter {
                isValidPlayerUrl(it.url) && !NativePlaybackAccess.playbackUnavailable(it.url) &&
                    !isCreatorSuppressed(currentHiddenCreators, it.platform, it.uploader, it.channelId) && MobsterFeedIdentity.key(it.url) != currentKey &&
                    MobsterFeedIdentity.key(it.url) !in blockedKeys
            }.distinctBy { MobsterFeedIdentity.key(it.url) }
            val byUrl = eligible.associateBy { it.url }
            runCatching {
                ensureVidzapPython(context)
                val candidates = JSONArray().apply {
                    eligible.forEach { item ->
                        put(
                            JSONObject()
                                .put("url", item.url)
                                .put("title", item.title)
                                .put("uploader", item.uploader)
                                .put("platform", item.platform)
                                .put("thumbnail", item.thumbnail)
                                .put("channel_id", item.channelId)
                                .put("creator_id", item.channelId)
                                .put("channel_url", item.channelUrl)
                                .put("creator_avatar", item.creatorAvatar)
                        )
                    }
                }
                val rankedJson = Python.getInstance().getModule("recommendation_engine")
                    .callAttr(
                        "rank_candidates_json",
                        candidates.toString(),
                        profile.toString(),
                        if (recommendationSurface in setOf("live", "shorts")) recommendationSurface else "home",
                        url
                    ).toString()
                val ranked = JSONArray(rankedJson)
                (0 until ranked.length()).mapNotNull { index ->
                    val item = ranked.optJSONObject(index) ?: return@mapNotNull null
                    // Ranking returns identities, not a replacement playback record.
                    // Preserve native download rights, stream metadata and queue fields.
                    byUrl[item.optString("url")]
                }.distinctBy { MobsterFeedIdentity.key(it.url) }
            }.onFailure {
                android.util.Log.w("MobsterPlayer", "Local recommendation ranking unavailable; keeping provider order", it)
            }.getOrDefault(eligible)
        }

    suspend fun loadMoreRecommendations() {
        if (recommendationsLoading || recommendationsExhausted) return
        val owner = MobsterFeedOwner.capture()
        val surface = if (recommendationSurface in setOf("shorts", "live")) recommendationSurface else "home"
        val query = if (recommendationExplore) "" else title.trim().take(100).ifBlank { uploader.trim().take(100) }
        val requestedPage = localRecommendationPage
        val requestedLane = recommendationContinuation
        val existing = recommendationItems
        recommendationsLoading = true
        recommendationFailure = false
        try {
            val result = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                val profile = FeedEngagement.profile(context)
                FeedEngagement.addSeenCandidates(profile, existing.map { it.url } + url)
                JSONObject(Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", query, 16, requestedPage, profile.toString(),
                        surface, requestedLane).toString())
            }
            if (!owner.matchesCurrent()) return
            val known = existing.mapTo(mutableSetOf()) { MobsterFeedIdentity.key(it.url) }
            known.add(MobsterFeedIdentity.key(url))
            val rows = result.optJSONArray("videos") ?: JSONArray()
            val candidates = buildList {
                for (i in 0 until rows.length()) {
                    val row = rows.optJSONObject(i) ?: continue
                    val candidate = row.optString("url")
                    val candidateTitle = row.optString("title")
                    if (!isValidPlayerUrl(candidate) || candidateTitle.isBlank() ||
                        row.optBoolean("is_live") != (surface == "live") ||
                        !known.add(MobsterFeedIdentity.key(candidate))) continue
                    if (surface != "shorts" && MobsterMediaSurfacePolicy.shortCandidate(candidate,
                            row.optInt("duration"), row.optInt("width"), row.optInt("height"))) continue
                    add(PlayerQueueItem(url = candidate, title = candidateTitle,
                        thumbnail = row.optString("thumbnail"), uploader = row.optString("uploader"),
                        platform = row.optString("platform"), channelId = row.optString("channel_id"),
                        channelUrl = row.optString("channel_url"), creatorAvatar = validatedPlaybackAvatar(row.optString("creator_avatar")),
                        isShort = MobsterMediaSurfacePolicy.shortCandidate(candidate, row.optInt("duration"), row.optInt("width"), row.optInt("height")), durationSeconds = row.optInt("duration").coerceAtLeast(0)))
                }
            }
            val ranked = rankPlayerRecommendations(candidates)
            if (!owner.matchesCurrent()) return
            // Preserve the visible prefix; rank only the newly fetched batch.
            val currentHiddenCreators = FeedEngagement.hiddenCreators(context)
            recommendationItems = (recommendationItems + ranked).filterNot {
                isCreatorSuppressed(currentHiddenCreators, it.platform, it.uploader, it.channelId)
            }.distinctBy { MobsterFeedIdentity.key(it.url) }
            recommendationEmptyPages = if (ranked.isEmpty()) recommendationEmptyPages + 1 else 0
            recommendationFailure = !result.optBoolean("ok") && ranked.isEmpty()
            result.optJSONObject("adaptive_ranker")?.let { FeedEngagement.saveAdaptiveRankerModel(context, it) }
            val nextLane = result.optJSONObject("providerContinuation")?.toString()
            if (!recommendationExplore && (ranked.isEmpty() || !result.optBoolean("has_more") || requestedPage >= 2)) {
                // Related candidates are finite. Continue into the personalized Home lanes.
                recommendationExplore = true
                localRecommendationPage = 0
                recommendationContinuation = "{}"
                recommendationEmptyPages = 0
            } else {
                localRecommendationPage = requestedPage + 1
                recommendationContinuation = nextLane ?: requestedLane
                if (recommendationExplore && recommendationEmptyPages >= 4) recommendationsExhausted = true
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (owner.matchesCurrent()) {
                recommendationFailure = true
                recommendationEmptyPages++
                if (recommendationEmptyPages >= 4) recommendationsExhausted = true
            }
        } finally {
            recommendationsLoading = false
        }
    }

    // Keep one in-flight request. A completed empty page can advance the lane
    // even when the list size and scroll extent have not changed.
    LaunchedEffect(url, title, fullscreen) {
        if (!isValidPlayerUrl(url) || fullscreen || returnToPlaylist || !liveStreamId.isNullOrBlank()) return@LaunchedEffect
        while (true) {
            val layout = recommendationScrollState.layoutInfo
            val lastVisible = layout.visibleItemsInfo.lastOrNull()?.index ?: -1
            val nearEnd = layout.totalItemsCount > 0 &&
                lastVisible >= (layout.totalItemsCount - 7).coerceAtLeast(0)
            if (!recommendationsExhausted && !recommendationsLoading &&
                (recommendationItems.isEmpty() || nearEnd)) {
                loadMoreRecommendations()
                delay(if (recommendationEmptyPages > 0) 1200L * recommendationEmptyPages.coerceAtMost(4) else 350L)
            } else delay(500)
        }
    }

    val activity = audioHostActivity(context)
    var playing by remember(url) { mutableStateOf(false) }
    LaunchedEffect(url, nativeUnavailable) {
        if (nativeUnavailable) MobsterPlaybackService.stopForExplicitVideo()
    }
    fun changeFullscreen(enabled: Boolean) {
        fullscreen = enabled
        motion.settle(true)
        VideoPresentation.setFullscreen(context, enabled)
    }
    fun minimizeVideo() {
        if (activity == null) return
        if (fullscreen) { changeFullscreen(false); return }
        VideoPresentation.setFullscreen(context, false)
        motion.settle(false)
    }

    LaunchedEffect(url, contentContext, title, thumbnail, uploader, platform, channelId, channelUrl, creatorAvatar,
        recommendationSurface, recommendationItems, liveStreamId, liveProvider, liveProviderStreamId) {
        MobsterVideoHandoff.rememberNative(
            PlayerQueueItem(url = url, title = title, thumbnail = thumbnail,
                uploader = uploader, platform = platform, channelId = channelId,
                channelUrl = channelUrl, contentContext = contentContext, creatorAvatar = creatorAvatar),
            recommendationSurface, recommendationItems, liveStreamId, liveProvider, liveProviderStreamId,
            offlinePlan?.groupId, offlinePlan?.current?.position
        )
    }

    androidx.activity.compose.BackHandler(enabled = fullscreen || expansion > 0f) {
        if (fullscreen) changeFullscreen(false) else minimizeVideo()
    }
    // The official embedded player's fullscreen callback owns its own window
    // while the native watch host remains in portrait. Do not fight orientation.
    SideEffect { if (youtubeId == null) VideoPresentation.setFullscreen(context, fullscreen) }

    var miniLarge by remember(url) { mutableStateOf(false) }
    var miniHidden by remember(url) { mutableStateOf(false) }
    var resumeOnReveal by remember(url) { mutableStateOf(false) }
    var miniHorizontal by remember(url) { mutableFloatStateOf(1f) }
    var miniVertical by remember(url) { mutableFloatStateOf(1f) }
    BoxWithConstraints(Modifier.fillMaxSize(), contentAlignment = Alignment.BottomEnd) {
        // The expanded watch toolbar overlays the actual media, not a blank row.
        val watchWidth = maxWidth
        val geometry = mobsterWatchGeometry(watchWidth.value, maxHeight.value, layoutAspect, 0f)
        val sideMargin = minOf(12f, maxWidth.value * .04f).dp
        val bottomMargin = minOf(76f + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding().value,
            maxHeight.value * .30f).dp
        val topMargin = minOf(WindowInsets.statusBars.asPaddingValues().calculateTopPadding().value + 12f,
            maxHeight.value * .15f).dp
        val mini = mobsterVideoMiniSize(
            (maxWidth.value - 2f * sideMargin.value).coerceAtLeast(0f),
            (maxHeight.value - bottomMargin.value - topMargin.value).coerceAtLeast(0f),
            layoutAspect, miniLarge
        )
        // An official provider cannot keep playing in the tiny native video tile:
        // its player must retain a visible 200×200 (minimum) viewport and controls.
        val compactEmbed = if (youtubeId != null) MobsterYouTubeEmbedContract.compactViewport(
            maxWidth.value - 2f * sideMargin.value,
            maxHeight.value - bottomMargin.value - topMargin.value,
            miniLarge
        ) else null
        val compactEmbedHeader = if (compactEmbed != null)
            MobsterYouTubeEmbedContract.COMPACT_HEADER_HEIGHT.dp else 0.dp
        val compactWidth = if (miniHidden) minOf(48.dp, maxWidth) else (compactEmbed?.width ?: mini.width).dp
        val smallVideoHeight = if (miniHidden) minOf(96.dp, maxHeight * .34f) else (compactEmbed?.height ?: mini.height).dp
        val smallHeight = smallVideoHeight + compactEmbedHeader
        val moveHorizontal = with(LocalDensity.current) {
            (maxWidth - sideMargin * 2 - compactWidth).toPx().coerceAtLeast(0f)
        }
        val moveVertical = with(LocalDensity.current) {
            (maxHeight - bottomMargin - topMargin - smallHeight).toPx().coerceAtLeast(0f)
        }
        val embedStatusInset = if (youtubeId != null)
            WindowInsets.statusBars.asPaddingValues().calculateTopPadding() else 0.dp
        val embedHeader = if (youtubeId != null) minOf(maxHeight * .25f, embedStatusInset + 44.dp) else 0.dp
        val expandedVideoHeight = if (fullscreen) maxHeight else if (youtubeId != null)
            minOf((maxHeight - embedHeader).coerceAtLeast(0.dp), maxOf(geometry.expandedVideoHeight.dp, 200.dp))
        else geometry.expandedVideoHeight.dp
        val videoHeight = smallVideoHeight + (expandedVideoHeight - smallVideoHeight) * expansion
        val headerHeight = compactEmbedHeader + (embedHeader - compactEmbedHeader) * expansion
        val mountOfficialEmbed = youtubeId != null && MobsterYouTubeEmbedContract.shouldMountWatch(
            expansion, compactEmbed != null, watchCommentsOpen
        )
        val travel = with(LocalDensity.current) { (maxHeight - smallHeight).toPx().coerceAtLeast(1f) }
        val margin = (1f - expansion)
        val miniShape = RoundedCornerShape(12.dp * margin)
        Column(Modifier.padding(start = sideMargin * margin, end = sideMargin * margin, bottom = bottomMargin * margin)
            .width(compactWidth + (watchWidth - compactWidth) * expansion)
            .height(smallHeight + (maxHeight - smallHeight) * expansion)
            .offset {
                IntOffset((-(1f - miniHorizontal) * moveHorizontal * margin).roundToInt(),
                    (-(1f - miniVertical) * moveVertical * margin).roundToInt())
            }
            .then(if (youtubeId == null || !mountOfficialEmbed) Modifier.clip(miniShape) else Modifier)
            .onGloballyPositioned { VideoPresentation.updateInteractiveBounds(context, it.boundsInWindow()) }
            .background(if (fullscreen) Color.Black else lerp(Color.Black,
                MaterialTheme.colorScheme.background, expansion))) {
            // Mobster navigation is outside the official iframe, never on top of
            // its video, title, ads, branding or playback controls.
            if (youtubeId != null && headerHeight > 0.dp) {
                // This header, not the iframe, provides Mobster's expand/close
                // and drag targets. Never put gesture or dismiss overlays over
                // the provider's own controls, ads or branding.
                val compactHeader = expansion < .05f && !motion.dragging
                val headerDrag = if (compactHeader && compactEmbed != null) Modifier
                    .pointerInput(url, moveHorizontal, moveVertical) {
                        detectDragGestures { change, amount ->
                            change.consume()
                            miniHorizontal = mobsterMiniAnchor(miniHorizontal, amount.x, moveHorizontal)
                            miniVertical = mobsterMiniAnchor(miniVertical, amount.y, moveVertical)
                        }
                    } else Modifier.mobsterPlayerDrag(motion, travelPx = travel)
                Row(Modifier.fillMaxWidth().height(headerHeight)
                    .clipToBounds().padding(top = embedStatusInset * expansion)
                    .background(Color.Black)
                    .then(headerDrag),
                    verticalAlignment = Alignment.CenterVertically) {
                    if (compactHeader && compactEmbed != null) {
                        IconButton(onClick = { motion.settle(true) }) {
                            Icon(Icons.Outlined.Fullscreen, "Expand video", tint = Color.White)
                        }
                        Box(Modifier.weight(1f).fillMaxHeight().semantics {
                            customActions = listOf(CustomAccessibilityAction(
                                if (miniLarge) "Reduce mini-player" else "Enlarge mini-player"
                            ) { miniLarge = !miniLarge; true })
                        }.pointerInput(url) {
                            detectTapGestures(onDoubleTap = { miniLarge = !miniLarge })
                        }, contentAlignment = Alignment.Center) {
                            Text(title, color = Color.White, style = MaterialTheme.typography.labelSmall,
                                maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        IconButton(onClick = { MobsterPlaybackService.stopForSurfaceChange(); onBack() }) {
                            Icon(Icons.Outlined.Close, "Close video", tint = Color.White)
                        }
                    } else {
                        IconButton(enabled = expansion > .9f, onClick = { minimizeVideo() }) {
                            Icon(Icons.Outlined.KeyboardArrowDown, "Minimize player", tint = Color.White)
                        }
                    }
                }
            }
            // The native player retains its existing compact/fullscreen ownership.
            Row(Modifier.fillMaxWidth().height(videoHeight), verticalAlignment = Alignment.CenterVertically) {
            Box(
                modifier = Modifier.width(compactWidth + (watchWidth - compactWidth) * expansion)
                    .height(videoHeight).then(if (youtubeId == null || !mountOfficialEmbed)
                        Modifier.clip(RoundedCornerShape(7.dp * margin)).clipToBounds() else Modifier)
                    .background(Color.Black)

            ) {
                androidx.compose.runtime.key(url, contentContext) {
                if (youtubeId != null) {
                    MobsterWatchProviderSlot(videoId = youtubeId, mount = mountOfficialEmbed, player = {
                        // Same keyed AndroidView throughout compact/expanded
                        // motion; no destruction/reload, no seek or play reset.
                        MobsterOfficialYouTubePlayer(youtubeId, modifier = Modifier.fillMaxSize(),
                            active = true, fullscreenEnabled = true,
                            onFullscreenStarting = { motion.snapExpanded() },
                            initialPositionMs = if (youtubeOpened) 0L else startPositionMs,
                            onPlaybackStarted = {
                                if (!youtubeOpened) { youtubeOpened = true; onPlaybackStarted() }
                            },
                            onPlayingChanged = {
                                playing = it
                                if (it) { ended = false; endSuggestionDismissed = false }
                            },
                            onEnded = { ended = true; advanceQueue() })
                    }, poster = {
                        // If the window cannot fit a compliant compact iframe
                        // (or a modal covers it), pause via disposal, show poster.
                        MobsterVideoPoster(url, thumbnail, title, Modifier.fillMaxSize())
                    })
                } else ResolvedMediaPlayer(
                    pageUrl = url,
                    mediaTitle = title,
                    thumbnailUrl = thumbnail,
                    attachActiveVideo = attachActiveVideo,
                    initialPositionMs = startPositionMs,
                    offlineProgressKey = offlinePlan?.let { MobsterOfflinePlaylistIndex.progressKey(it.groupId, it.current.position) },
                    requestHeadersJson = requestHeadersJson,
                    contentContext = contentContext,
                    modifier = Modifier.fillMaxSize(),
                    uploader = uploader,
                    platform = platform,
                    recommendationSurface = recommendationSurface,
                    onPlaybackStarted = onPlaybackStarted,
                    isFullscreen = fullscreen,
                    onToggleFullscreen = { changeFullscreen(!fullscreen) },
                    onMinimizeWatch = { minimizeVideo() },
                    onNextVideo = if (offlinePlan != null) offlinePlan.upcoming.firstOrNull()?.let { next ->
                        { launchOfflineEntry(next) }
                    } else recommendationItems.firstOrNull()?.let { next ->
                        { launchQueuedVideo(next, recommendationItems.drop(1)) }
                    },
                    onDownload = { requestVideoDownload() },
                    allowNativeDownload = ownedNativeDownload,
                    presentationMotion = motion,
                    watchTravelPx = travel,
                    onMetadata = { description = it },
                    onVideoAspect = { sourceAspect = it },
                    onPlayingChanged = {
                        playing = it
                        if (it) {
                            ended = false
                            endSuggestionDismissed = false
                        }
                    },
                    onEnded = { ended = true; advanceQueue() }
                )
                }

                if (youtubeId == null && !nativeUnavailable && ended && !endSuggestionDismissed && expansion > .9f && !nextNavigationStarted) {
                    recommendationItems.firstOrNull()?.let { next ->
                        Surface(Modifier.fillMaxSize(), color = Color.Black.copy(alpha = .94f),
                            contentColor = Color.White) {
                            Column(Modifier.fillMaxSize().padding(12.dp),
                                verticalArrangement = Arrangement.Center) {
                                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                    Text("Suggested video", Modifier.weight(1f),
                                        style = MaterialTheme.typography.labelLarge)
                                    IconButton(onClick = { endSuggestionDismissed = true }) {
                                        Icon(Icons.Outlined.Close, "Dismiss suggested video", tint = Color.White)
                                    }
                                }
                                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp))
                                    .clickable { launchQueuedVideo(next, recommendationItems.drop(1)) },
                                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                                    verticalAlignment = Alignment.CenterVertically) {
                                    MobsterVideoPoster(next.url, next.thumbnail, contentDescription = null,
                                        modifier = Modifier.fillMaxWidth(.48f).aspectRatio(16f / 9f)
                                            .clip(RoundedCornerShape(8.dp)),
                                        contentScale = ContentScale.Crop) {
                                        Icon(Icons.Outlined.PlayArrow, contentDescription = null)
                                    }
                                    Column(Modifier.weight(1f)) {
                                        Text(next.title, maxLines = 3, overflow = TextOverflow.Ellipsis,
                                            style = MaterialTheme.typography.titleSmall)
                                        if (next.uploader.isNotBlank()) Text(next.uploader,
                                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                                            color = Color.White.copy(alpha = .7f),
                                            style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                        }
                    }
                }
                // Pulse is mounted only for an eligible currently-live session opened in Mobster.
                // Ordinary VOD and third-party playback never receive this layer.
                if (youtubeId == null && !nativeUnavailable && expansion > .9f && !motion.dragging && !liveStreamId.isNullOrBlank() &&
                    !liveProvider.isNullOrBlank() &&
                    !liveProviderStreamId.isNullOrBlank()
                ) {
                    MobsterPulseOverlay(
                        streamId = liveStreamId.orEmpty(),
                        provider = liveProvider.orEmpty(),
                        providerStreamId = liveProviderStreamId.orEmpty(),
                        modifier = Modifier.fillMaxSize()
                    )
                }
                if (compactEmbed == null && !fullscreen && expansion < .05f && !motion.dragging && miniHidden) {
                    Box(Modifier.matchParentSize().background(MaterialTheme.colorScheme.surfaceVariant)
                        .clickable { miniHidden = false
                            if (resumeOnReveal) MobsterPlaybackService.resumeHiddenVideo(url, contentContext)
                            resumeOnReveal = false
                        }, contentAlignment = Alignment.Center) {
                        Icon(Icons.Outlined.PlayArrow, "Show video mini-player",
                            tint = MaterialTheme.colorScheme.onSurface)
                    }
                } else if (compactEmbed == null && !fullscreen && expansion < .05f && !motion.dragging) {
                    val miniControlSize = minOf(44.dp, compactWidth / 2, smallHeight)
                    Box(Modifier.matchParentSize()
                        .semantics {
                            onClick(label = "Expand video") { motion.settle(true); true }
                            customActions = listOf(CustomAccessibilityAction(
                                if (miniLarge) "Reduce mini-player" else "Enlarge mini-player"
                            ) { miniLarge = !miniLarge; true })
                        }
                        .pointerInput(url, moveHorizontal, moveVertical) {
                            val tracker = androidx.compose.ui.input.pointer.util.VelocityTracker()
                            var delta = androidx.compose.ui.geometry.Offset.Zero
                            detectDragGestures(
                                onDragStart = { delta = androidx.compose.ui.geometry.Offset.Zero; tracker.resetTracking() },
                                onDrag = { change, amount ->
                                    change.consume()
                                    delta += amount
                                    tracker.addPosition(change.uptimeMillis, delta)
                                    miniHorizontal = mobsterMiniAnchor(miniHorizontal, amount.x, moveHorizontal)
                                    miniVertical = mobsterMiniAnchor(miniVertical, amount.y, moveVertical)
                                },
                                onDragEnd = {
                                    if (!nativeUnavailable) {
                                        val side = mobsterMiniHideSide(miniHorizontal, delta.x / density, tracker.calculateVelocity().x / density)
                                        if (side != 0) {
                                            miniHorizontal = if (side < 0) 0f else 1f
                                            MobsterPlaybackService.pauseHiddenVideo(url, contentContext)?.let { wasPlaying ->
                                                resumeOnReveal = wasPlaying
                                                miniHidden = true
                                            }
                                        }
                                    }
                                }
                            )
                        }
                        .pointerInput(url) {
                            detectTapGestures(onTap = { motion.settle(true) },
                                onDoubleTap = { miniLarge = !miniLarge })
                        })
                    if (!nativeUnavailable) IconButton(onClick = { MobsterPlaybackService.toggleVideo(url) },
                        modifier = Modifier.align(Alignment.TopStart).size(miniControlSize)
                            .background(Color.Black.copy(alpha = .5f), CircleShape)) {
                        Icon(if (playing) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                            if (playing) "Pause" else "Play", tint = Color.White)
                    }
                    IconButton(onClick = { MobsterPlaybackService.stopForSurfaceChange(); onBack() },
                        modifier = Modifier.align(Alignment.TopEnd).size(miniControlSize)
                            .background(Color.Black.copy(alpha = .5f), CircleShape)) {
                        Icon(Icons.Outlined.Close, "Close video", tint = Color.White)
                    }
                }
            }
            }

            if (!fullscreen && expansion > .1f && !isValidPlayerUrl(url)) {
                if (offlinePlan == null) {
                    Text(title, Modifier.padding(16.dp), style = MaterialTheme.typography.titleLarge)
                } else LazyColumn(
                    modifier = Modifier.weight(1f).fillMaxWidth().navigationBarsPadding(),
                    state = recommendationScrollState, contentPadding = PaddingValues(MobsterSpacing.md),
                    verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)
                ) {
                    item(key = "offline-title") {
                        Text("${offlinePlan.current.position}. $title", style = MaterialTheme.typography.titleLarge)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Up next in playlist", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                            Text("Autoplay", style = MaterialTheme.typography.labelMedium)
                            Switch(checked = autoplayNext, enabled = offlinePlan.upcoming.isNotEmpty(), onCheckedChange = {
                                autoplayNext = it
                                playerPreferences.edit().putBoolean(autoplayPreference, it).apply()
                            })
                        }
                    }
                    itemsIndexed(offlinePlan.upcoming, key = { _, entry -> entry.position }) { _, entry ->
                        Surface(onClick = { launchOfflineEntry(entry) }, modifier = Modifier.fillMaxWidth(),
                            color = MaterialTheme.colorScheme.background) {
                            Text("${entry.position}. ${entry.title}", Modifier.padding(vertical = MobsterSpacing.sm),
                                style = MaterialTheme.typography.bodyLarge)
                        }
                    }
                }
            }
            if (!fullscreen && expansion > .1f && isValidPlayerUrl(url)) {
                LazyColumn(
                    modifier = Modifier.weight(1f).fillMaxWidth().navigationBarsPadding(),
                    state = recommendationScrollState,
                    contentPadding = PaddingValues(MobsterSpacing.md),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    item(key = "video-details") {
                    Column(Modifier.fillMaxWidth(),
                        verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        title,
                        modifier = Modifier.fillMaxWidth().padding(top = MobsterSpacing.xs),
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.SemiBold,
                        color = MaterialTheme.colorScheme.onSurface,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis
                    )
                    if (description.isNotBlank()) Row(Modifier.fillMaxWidth()
                        .clickable { descriptionExpanded = true }.padding(vertical = 2.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text(description, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                        Text("More", modifier = Modifier.padding(start = 8.dp),
                            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurface)
                    }
                    if (uploader.isNotBlank() || channelId.isNotBlank() || channelUrl.isNotBlank()) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp)
                        ) {
                            MobsterPlaybackCreatorAvatar(url, channelId, creatorAvatar, 40.dp, active = expansion >= .99f)
                            Text(
                                uploader.ifBlank { "Creator" },
                                modifier = Modifier.weight(1f),
                                style = MaterialTheme.typography.bodyMedium,
                                color = MaterialTheme.colorScheme.onSurface,
                                maxLines = 1
                            )
                            MobsterCreatorFollowAction(platform,channelId,channelUrl,uploader,
                                allowNative=MobsterCommunityMedia.isReference(url))
                        }
                    }
                    val toggleLike: () -> Unit = {
                                FeedEngagement.toggleReaction(
                                    context, "like", url, title, uploader, platform,
                                    surface = recommendationSurface
                                )
                                if (nativeLibraryOwner == null) {
                                    liked = FeedEngagement.isLiked(context, url)
                                    disliked = FeedEngagement.isDisliked(context, url)
                                }
                            }
                    val toggleDislike: () -> Unit = {
                                FeedEngagement.toggleReaction(
                                    context, "dislike", url, title, uploader, platform,
                                    surface = recommendationSurface
                                )
                                if (nativeLibraryOwner == null) {
                                    liked = FeedEngagement.isLiked(context, url)
                                    disliked = FeedEngagement.isDisliked(context, url)
                                }
                            }
                    val toggleSave: () -> Unit = {
                            val selected = FeedEngagement.toggleSaved(
                                context, url, title, uploader, platform,
                                surface = recommendationSurface
                            )
                            if (nativeLibraryOwner == null) saved = selected
                        }
                    val shareVideo: () -> Unit = share@{
                            if(nativeLibraryOwner!=null && nativePostForShare!=null && liveStreamId.isNullOrBlank()) {
                                nativeShareOpen=true
                                return@share
                            }
                            FeedEngagement.record(
                                context, "share_intent", url, title, uploader, platform,
                                surface = recommendationSurface
                            )
                            val send = Intent(Intent.ACTION_SEND).apply {
                                type = "text/plain"
                                putExtra(Intent.EXTRA_TEXT, url)
                            }
                            runCatching {
                                context.startActivity(Intent.createChooser(send, "Share video"))
                            }.onFailure {
                                Toast.makeText(context, "Unable to share this video.", Toast.LENGTH_SHORT).show()
                            }
                        }
                    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (liveStreamId.isNullOrBlank()) {
                            MobsterWatchAction(Icons.Outlined.FavoriteBorder,
                                (if (liked) "Liked" else "Like") + (watchEngagement?.likes?.let { " · $it" } ?: ""),
                                selected = liked, onClick = toggleLike)
                            MobsterWatchAction(Icons.Outlined.ThumbDown, if (disliked) "Disliked" else "Dislike",
                                selected = disliked, onClick = toggleDislike)
                        }
                        // Show the action only when Mobster can actually offer an authorized download.
                        if (downloadUnavailableReason == null) MobsterWatchAction(Icons.Outlined.Download, "Download",
                            onClick = { requestVideoDownload() })
                        MobsterWatchAction(Icons.Outlined.Share, "Share", onClick = shareVideo)
                        MobsterWatchAction(Icons.Outlined.BookmarkBorder, if (saved) "Saved" else "Save",
                            selected = saved, onClick = toggleSave)
                        WatchFeedback(url, channelId) {
                            MobsterPlaybackService.stopForSurfaceChange()
                            onBack()
                        }
                    }
                    // Official playback has no downloadable stream; do not add a disabled
                    // action or repetitive explanation beneath the provider's visible UI.
                    if (youtubeId == null && liveStreamId.isNullOrBlank() && downloadUnavailableReason != null) {
                        Text(downloadUnavailableReason, style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (liveStreamId.isNullOrBlank()) Surface(
                        onClick = { watchCommentsOpen = true },
                        shape = RoundedCornerShape(16.dp),
                        color = MaterialTheme.colorScheme.surfaceVariant,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(watchDiscussionCount?.let { "Comments · ${it.compactLabel}" } ?: "Comments", style = MaterialTheme.typography.titleSmall)
                                Text("View comments and replies", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.bodySmall)
                            }
                            Icon(Icons.Outlined.ChatBubbleOutline, "Open comments", tint = MaterialTheme.colorScheme.onSurface)
                        }
                    }
                    if (liveStreamId.isNullOrBlank()) {
                        Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    if (returnToPlaylist) "Up next in playlist" else "Up next",
                                    style = MaterialTheme.typography.titleMedium,
                                    fontWeight = FontWeight.SemiBold
                                )
                                Spacer(Modifier.weight(1f))
                                Text("Autoplay", style = MaterialTheme.typography.labelMedium,
                                    modifier = Modifier.padding(end = 8.dp),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Switch(
                                    enabled = recommendationItems.isNotEmpty(),
                                    checked = autoplayNext,
                                    onCheckedChange = {
                                        autoplayNext = it
                                        playerPreferences.edit().putBoolean(autoplayPreference, it).apply()
                                    }
                                )
                            }
                        }
                    }
                    }
                    }
                    if (liveStreamId.isNullOrBlank()) {
                        itemsIndexed(recommendationItems, key = { _, item -> MobsterFeedIdentity.key(item.url) }) { index, item ->
                            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
                                .clickable { launchQueuedVideo(item, recommendationItems.drop(index + 1)) },
                                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                MobsterVideoPoster(item.url, item.thumbnail, contentDescription = item.title,
                                    modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f)
                                        .clip(RoundedCornerShape(12.dp))
                                        .background(MaterialTheme.colorScheme.surfaceVariant),
                                    contentScale = ContentScale.Crop) {
                                    Icon(Icons.Outlined.PlayArrow, contentDescription = null,
                                        tint = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                Column(Modifier.fillMaxWidth().padding(bottom = 10.dp),
                                    verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                    Text(item.title, style = MaterialTheme.typography.titleMedium, maxLines = 2,
                                        overflow = TextOverflow.Ellipsis)
                                    Text(item.uploader.ifBlank { item.platform }, style = MaterialTheme.typography.bodySmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                                        overflow = TextOverflow.Ellipsis)
                                }
                            }
                        }
                    }
                    if (recommendationsLoading) {
                        item(key = "recommendations-loading") {
                        Box(Modifier.fillMaxWidth().padding(vertical = 18.dp), contentAlignment = Alignment.Center) {
                            androidx.compose.material3.CircularProgressIndicator(
                                modifier = Modifier.size(22.dp),
                                strokeWidth = 2.dp
                            )
                        }
                        }
                    }
                    if (recommendationsExhausted && !recommendationsLoading) {
                        item(key = "recommendations-retry") {
                        Column {
                        Text(if (recommendationFailure) "Sources temporarily unavailable" else "Finding more videos is taking longer",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        TextButton(onClick = {
                            recommendationEmptyPages = 0
                            recommendationsExhausted = false
                            recommendationFailure = false
                            recommendationContinuation = "{}"
                            localRecommendationPage++
                        }) { Text("Retry") }
                        }
                        }
                    }
                    item(key = "recommendations-bottom") { Spacer(Modifier.height(MobsterSpacing.sm)) }
                }
            }
        }
    }

    if (watchCommentsOpen) MobsterDiscussionSheet(url, onCount = { watchDiscussionCount = it }) { watchCommentsOpen = false }
    val shareOwner=nativeLibraryOwner
    if(nativeShareOpen && shareOwner!=null && nativePostForShare!=null)
        MobsterNativeShareSheet(shareOwner,nativePostForShare,title) { nativeShareOpen=false }
    if (descriptionExpanded) ModalBottomSheet(onDismissRequest = { descriptionExpanded = false },
        containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
        contentColor = MaterialTheme.colorScheme.onBackground) {
        Text(description, Modifier.verticalScroll(rememberScrollState()).padding(20.dp))
    }
    if (showDownloadOptions) {
        DownloadOptionsSheet(
            url = url,
            mediaTitle = title,
            onDismiss = { showDownloadOptions = false },
            headersJson = requestHeadersJson
        )
    }
}

private fun isTransientPlaybackResolutionFailure(message: String): Boolean {
    val value = message.lowercase()
    return listOf(
        "timed out", "timeout", "connection reset", "connection refused",
        "temporary failure", "network is unreachable", "502", "503", "504", "429"
    ).any { value.contains(it) }
}

@OptIn(UnstableApi::class)
@Composable
internal fun ResolvedMediaPlayer(
    pageUrl: String,
    mediaTitle: String,
    requestHeadersJson: String,
    modifier: Modifier = Modifier,
    thumbnailUrl: String = "",
    autoplayMuted: Boolean = false,
    uploader: String = "",
    platform: String = "",
    contentContext: CatalogContentContext? = null,
    recommendationSurface: String = "home",
    showPlayerMenu: Boolean = true,
    onPlaybackStarted: () -> Unit,
    isFullscreen: Boolean = false,
    onToggleFullscreen: () -> Unit = {},
    onDownload: () -> Unit = {},
    onMetadata: (String) -> Unit = {},
    onEnded: (() -> Unit)? = null,
    onProgress: ((positionMs: Long, durationMs: Long) -> Unit)? = null,
    onPlayingChanged: (Boolean) -> Unit = {},
    onUserInteraction: () -> Unit = {},
    attachActiveVideo: Boolean = false,
    initialPositionMs: Long = 0L,
    offlineProgressKey: String? = null,
    presentationMotion: MobsterPlayerMotion? = null,
    watchTravelPx: Float = 1f,
    onMinimizeWatch: (() -> Unit)? = null,
    onNextVideo: (() -> Unit)? = null,
    onClosePlayer: (() -> Unit)? = null,
    onVideoAspect: (Float) -> Unit = {},
    allowNativeDownload: Boolean = false,
    foregroundOnly: Boolean = false
) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val isWatchSurface = presentationMotion != null
    // The compact and expanded watch host are the same foreground owner.
    // Inline cards may remain composed below it, but must not submit sources,
    // issue controls or report duplicate watch evidence while it is active.
    fun surfaceMayControl() = mayControlWatchSurface(isWatchSurface, VideoPresentation.active)
    val inlineSuppressed = !surfaceMayControl()
    if (NativePlaybackAccess.requiresAuthorizedStream(pageUrl)) {
        val unavailableGestureModifier = if (presentationMotion != null) Modifier.mobsterWatchSurfaceGestures(
            presentationMotion, isFullscreen, watchTravelPx,
            canControl = { surfaceMayControl() },
            onEnterFullscreen = onToggleFullscreen,
            onExitFullscreen = onToggleFullscreen,
            onMinimize = { onMinimizeWatch?.invoke() },
            onZoom = {}
        ) else Modifier
        Box(modifier.fillMaxSize()) {
            NativePlaybackUnavailable(pageUrl, thumbnailUrl, mediaTitle,
                Modifier.fillMaxSize().then(unavailableGestureModifier), showReason = !inlineSuppressed)
            if (!inlineSuppressed && (presentationMotion?.progress ?: 1f) > .85f) {
                if (onMinimizeWatch != null) IconButton(onClick = onMinimizeWatch,
                    modifier = Modifier.align(Alignment.TopStart)
                        .then(if (isFullscreen) Modifier else Modifier.statusBarsPadding())) {
                    Icon(Icons.Outlined.KeyboardArrowDown, if (isFullscreen) "Exit fullscreen" else "Minimize player", tint = Color.White)
                } else if (onClosePlayer != null) IconButton(onClick = onClosePlayer,
                    modifier = Modifier.align(Alignment.TopStart)) {
                    Icon(Icons.Outlined.Close, "Close video", tint = Color.White)
                }
            }
        }
        return
    }
    val localProgressKey = remember(pageUrl, contentContext, offlineProgressKey) {
        offlineProgressKey ?: LocalPlaybackProgressStore.key(pageUrl, contentContext)
    }
    var connectedBinder by remember { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    var playbackBinder by remember { mutableStateOf<MobsterPlaybackService.LocalBinder?>(null) }
    // Binding may finish while the Activity is backgrounded. Do not publish a
    // new binder to the source-submission effect until this host is resumed.
    LaunchedEffect(connectedBinder, lifecycle) {
        val connected = connectedBinder
        if (connected == null) playbackBinder = null
        else lifecycle.withResumed {
            if (connectedBinder === connected) playbackBinder = connected
        }
    }
    DisposableEffect(context, pageUrl, contentContext, foregroundOnly) {
        val appContext = context.applicationContext
        var disposed = false
        var localBinder: MobsterPlaybackService.LocalBinder? = null
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, service: IBinder) {
                if (disposed) return
                localBinder = service as? MobsterPlaybackService.LocalBinder
                connectedBinder = localBinder
            }
            override fun onServiceDisconnected(name: ComponentName) {
                if (disposed) return
                val previous = localBinder
                localBinder = null
                if (connectedBinder === previous) connectedBinder = null
                if (playbackBinder === previous) playbackBinder = null
            }
        }
        val serviceIntent = Intent(appContext, MobsterPlaybackService::class.java)
        runCatching { appContext.startService(serviceIntent) }
        val bindIntent = Intent(appContext, MobsterPlaybackService::class.java)
            .setAction(MobsterPlaybackService.ACTION_LOCAL_BIND)
        val bound = runCatching {
            appContext.bindService(bindIntent, connection, Context.BIND_AUTO_CREATE)
        }.getOrDefault(false)
        onDispose {
            disposed = true
            val previous = localBinder
            if (foregroundOnly) previous?.let { binder ->
                if (surfaceMayControl() && binder.ownsVideo(pageUrl, contentContext))
                    binder.stopPlayback(preserveMusic = true, restoreSuspendedMusic = true)
            }
            localBinder = null
            if (bound) runCatching { appContext.unbindService(connection) }
            if (connectedBinder === previous) connectedBinder = null
            if (playbackBinder === previous) playbackBinder = null
        }
    }
    var discussionOpen by remember(pageUrl, contentContext, isFullscreen) { mutableStateOf(false) }
    if (discussionOpen) MobsterDiscussionSheet(pageUrl) { discussionOpen = false }
    val currentNativeSession by MobsterSession.sessionGeneration.collectAsState()
    val resolverSession = currentNativeSession.takeIf { MediaPlaybackCache.isAccountScoped(pageUrl) }
    var resolveAttempt by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(0) }
    // A retry must not submit the previous attempt\u0027s resolved source while the new resolver starts.
    var resolvedAttempt by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableIntStateOf(-1) }
    var attachedExistingSource by remember(pageUrl, contentContext, resolverSession) { mutableStateOf(false) }
    var recoveryPlayWhenReady by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<Boolean?>(null) }
    var recoveryVolume by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<Float?>(null) }
    var recoveryParameters by remember(pageUrl, contentContext, resolverSession) {
        mutableStateOf<androidx.media3.common.TrackSelectionParameters?>(null)
    }
    var automaticNetworkRecoveryAttempts by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableIntStateOf(0) }
    var automaticDecoderRecoveryAttempts by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableIntStateOf(0) }
    var preferAvcOnNextResolve by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(false) }
    var streamUrl by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf("") }
    var videoTrackUrl by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf("") }
    var audioTrackUrl by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf("") }
    var resolvedMimeType by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf("") }
    var resolvedHeight by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableIntStateOf(0) }
    var preferredMaxVideoHeight by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableIntStateOf(0) }
    var resolvedNativeSession by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<Long?>(null) }
    var nativeHlsDeadlineMs by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<Long?>(null) }
    var nativeQualityOverride by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<String?>(null) }
    var requestedNativeQuality by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<Int?>(null) }
    var resolvedNativeQuality by remember(pageUrl, contentContext, resolverSession) { mutableStateOf<Int?>(null) }
    val nativeRecovery = remember(pageUrl, contentContext, resolverSession) { NativeGrantRecovery() }
    var pendingQualitySeekPositionMs by remember(pageUrl, requestHeadersJson, localProgressKey, initialPositionMs, foregroundOnly, resolverSession) {
        val saved = if (foregroundOnly) null else LocalPlaybackProgressStore.get(context, localProgressKey)
        mutableStateOf(initialPositionMs.takeIf { it > 0L } ?: saved?.resumePositionMs()
            ?: 0L.takeIf { offlineProgressKey != null })
    }
    var resolvedIsLive by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(false) }
    var retryDelayMs by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(0L) }
    var httpHeaders by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(emptyMap<String, String>()) }
    var videoHeaders by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(emptyMap<String, String>()) }
    var audioHeaders by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf(emptyMap<String, String>()) }
    var subtitleConfigurations by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) {
        mutableStateOf(emptyList<MediaItem.SubtitleConfiguration>())
    }
    var error by remember(pageUrl, requestHeadersJson, contentContext, resolverSession) { mutableStateOf("") }
    var firstFrameRendered by remember(pageUrl, contentContext, resolverSession) { mutableStateOf(false) }
    var resolveCompletedAtMs by remember(pageUrl, contentContext, resolverSession) { mutableStateOf(0L) }
    var mediaSourceSubmittedAtMs by remember(pageUrl, contentContext, resolverSession) { mutableStateOf(0L) }
    var playbackBuffering by remember(pageUrl, contentContext, resolverSession) { mutableStateOf(false) }
    var playbackFeedback by remember(pageUrl, contentContext, resolverSession) { mutableStateOf("") }
    var feedbackVersion by remember(pageUrl, contentContext, resolverSession) { mutableIntStateOf(0) }
    fun showPlaybackFeedback(value: String) {
        playbackFeedback = value
        feedbackVersion += 1
    }
    LaunchedEffect(feedbackVersion) {
        if (playbackFeedback.isNotBlank()) {
            delay(700)
            playbackFeedback = ""
        }
    }
    var gestureMessage by remember(pageUrl, contentContext, resolverSession) { mutableStateOf("") }
    var gestureFeedbackVersion by remember(pageUrl, contentContext, resolverSession) { mutableIntStateOf(0) }
    LaunchedEffect(pageUrl, requestHeadersJson, contentContext, resolverSession, resolveAttempt, inlineSuppressed,
        if (attachActiveVideo && resolveAttempt == 0) playbackBinder else null) {
        resolvedAttempt = -1
        attachedExistingSource = false
        if (inlineSuppressed || !surfaceMayControl()) return@LaunchedEffect
        val attempt = resolveAttempt
        if (attachActiveVideo && attempt == 0) {
            val binder = playbackBinder ?: return@LaunchedEffect
            if (binder.canAttachVideo(pageUrl, contentContext)) {
                // Do not resubmit a source, seek to a stale checkpoint, or
                // change paused/playing state during a surface-only handoff.
                pendingQualitySeekPositionMs = null
                resolvedIsLive = binder.player.isCurrentMediaItemLive
                playbackBuffering = binder.player.playbackState == Player.STATE_BUFFERING
                firstFrameRendered = binder.player.playbackState == Player.STATE_READY ||
                    binder.player.playbackState == Player.STATE_ENDED
                attachedExistingSource = true
                resolvedNativeSession = if (MediaPlaybackCache.isAccountScoped(pageUrl))
                    MobsterSession.sessionGeneration.value else null
                resolvedAttempt = attempt
                return@LaunchedEffect
            }
        }
        if (Uri.parse(pageUrl).scheme in setOf("file", "content")) {
            lifecycle.withResumed { }
            currentCoroutineContext().ensureActive()
            if (!surfaceMayControl()) return@LaunchedEffect
            firstFrameRendered = false
            streamUrl = pageUrl
            resolvedAttempt = attempt
            return@LaunchedEffect
        }
        if (retryDelayMs > 0L) {
            error = "Reconnecting to live stream…"
            delay(retryDelayMs)
            retryDelayMs = 0L
        }
        streamUrl = ""
        firstFrameRendered = false
        resolveCompletedAtMs = 0L
        mediaSourceSubmittedAtMs = 0L
        playbackBuffering = false
        videoTrackUrl = ""
        audioTrackUrl = ""
        resolvedMimeType = ""
        resolvedHeight = 0
        resolvedIsLive = false
        httpHeaders = emptyMap()
        videoHeaders = emptyMap()
        audioHeaders = emptyMap()
        subtitleConfigurations = emptyList()
        error = ""
        try {
            // Public extraction never imports browser cookies or account credentials.
            val resolverHeaders = runCatching {
                val headers = JSONObject(requestHeadersJson.ifBlank { "{}" })
                if (!headers.has("Referer") && !headers.has("referer")) headers.put("Referer", pageUrl)
                if (!headers.has("User-Agent") && !headers.has("user-agent")) {
                    headers.put("User-Agent", android.webkit.WebSettings.getDefaultUserAgent(context))
                }
                headers.toString()
            }.getOrDefault(requestHeadersJson)
            // The shared resolver owns capability routing, safe header filtering,
            // direct-media fast paths and provider adapter selection for every surface.
            val resolveStartedAtMs = SystemClock.elapsedRealtime()
            val sourceHost = runCatching { Uri.parse(pageUrl).host.orEmpty() }.getOrDefault("unknown")
            android.util.Log.i(
                "MobsterPlaybackMetrics",
                "stage=resolve_start surface=$recommendationSurface attempt=$resolveAttempt host=$sourceHost"
            )
            val preparedQuality = nativeQualityOverride
            nativeQualityOverride = null
            val raw = preparedQuality ?: if (MobsterCommunityMedia.isReference(pageUrl)) {
                MobsterCommunityMedia.resolvePlayback(pageUrl, requestedNativeQuality)
            } else PlaybackStreamResolver.resolve(
                context,
                pageUrl,
                resolverHeaders,
                forceRefresh = resolveAttempt > 0,
                preferredVideoCodec = if (preferAvcOnNextResolve) "avc1" else null,
                maxVideoHeight = preferredMaxVideoHeight.takeIf { it > 0 },
                contentContext = contentContext
            )
            currentCoroutineContext().ensureActive()
            val resolveElapsedMs = SystemClock.elapsedRealtime() - resolveStartedAtMs
            lifecycle.withResumed { }
            currentCoroutineContext().ensureActive()
            if (!surfaceMayControl() || attempt != resolveAttempt || (resolverSession != null &&
                    resolverSession != MobsterSession.sessionGeneration.value)) return@LaunchedEffect
            resolveCompletedAtMs = SystemClock.elapsedRealtime()
            val json = JSONObject(raw)
            android.util.Log.i(
                "MobsterPlaybackMetrics",
                "stage=resolve_complete surface=$recommendationSurface attempt=$resolveAttempt " +
                    "duration_ms=$resolveElapsedMs success=" + json.optBoolean("ok") +
                    " provider=" + json.optString("provider_id", "unknown")
            )
            if (json.optBoolean("ok")) {
                val generation = json.optLong("native_session_generation", -1L)
                if (MediaPlaybackCache.isAccountScoped(pageUrl) &&
                    generation != MobsterSession.sessionGeneration.value) {
                    error = "Playback account changed. Retry to reopen."
                    return@LaunchedEffect
                }
                resolvedNativeSession = generation.takeIf { it >= 0L }
                nativeHlsDeadlineMs = json.optLong("native_hls_deadline_ms", 0L).takeIf { it > 0L }
                streamUrl = json.optString("url")
                if (MobsterCommunityMedia.isReference(pageUrl)) resolvedNativeQuality = json.optInt("selected_quality",0)
                videoTrackUrl = json.optString("video_url")
                audioTrackUrl = json.optString("audio_url")
                resolvedMimeType = json.optString("mime_type")
                resolvedHeight = json.optInt("height", 0).coerceIn(0, 4320)
                resolvedIsLive = json.optBoolean("is_live") ||
                    json.optString("live_status").equals("is_live", true)
                fun readHeaders(key: String): Map<String, String> {
                    val source = json.optJSONObject(key) ?: return emptyMap()
                    val result = linkedMapOf<String, String>()
                    val keys = source.keys()
                    while (keys.hasNext()) {
                        val name = keys.next()
                        val value = source.optString(name)
                        if (value.isNotBlank()) result[name] = value
                    }
                    return result
                }
                httpHeaders = readHeaders("http_headers")
                videoHeaders = readHeaders("video_headers")
                audioHeaders = readHeaders("audio_headers")
                onMetadata(json.optString("description"))
                val subtitleArray = json.optJSONArray("subtitles")
                subtitleConfigurations = buildList {
                    val nativeTrack = MobsterNativeCaption.configuration(json, pageUrl)
                    nativeTrack?.let { add(it) }
                    var defaultTrackAssigned = nativeTrack != null
                    if (subtitleArray != null) for (index in 0 until subtitleArray.length()) {
                        val track = subtitleArray.optJSONObject(index) ?: continue
                        val trackUrl = track.optString("url")
                        val language = track.optString("language")
                        val mime = when (track.optString("ext").lowercase()) {
                            "vtt" -> MimeTypes.TEXT_VTT
                            "srt" -> MimeTypes.APPLICATION_SUBRIP
                            "ttml" -> MimeTypes.APPLICATION_TTML
                            "ass", "ssa" -> MimeTypes.TEXT_SSA
                            else -> null
                        }
                        if ((trackUrl.startsWith("https://") || trackUrl.startsWith("http://")) && mime != null) {
                            val label = track.optString("name").ifBlank { language }
                            val configuration = MediaItem.SubtitleConfiguration.Builder(Uri.parse(trackUrl))
                                .setMimeType(mime)
                                .setLanguage(language)
                                .setLabel(label)
                                .setRoleFlags(C.ROLE_FLAG_SUBTITLE)
                            // Only auto-select the track yt-dlp identified as matching
                            // the source audio language. Never default an unrelated translation.
                            if (track.optBoolean("is_default", false) && !defaultTrackAssigned) {
                                configuration.setSelectionFlags(C.SELECTION_FLAG_DEFAULT)
                                defaultTrackAssigned = true
                            }
                            add(configuration.build())
                        }
                    }
                }
                resolvedAttempt = attempt
            } else {
                val detail = json.optString("error", "This source did not expose a playable stream.")
                val retryableFailure = json.optBoolean("retryable") ||
                    isTransientPlaybackResolutionFailure(detail)
                if (retryableFailure && automaticNetworkRecoveryAttempts < 2) {
                    automaticNetworkRecoveryAttempts++
                    error = "Retrying stream resolution…"
                    delay(350L * automaticNetworkRecoveryAttempts)
                    resolveAttempt += 1
                    return@LaunchedEffect
                }
                error = if (MobsterPlaybackRouter.youtubeVideoId(pageUrl) == null) detail else {
                    when (json.optString("error_code")) {
                        "rate_limited" -> "YouTube is busy. Try again later."
                        "access_denied", "authentication_required", "provider_verification_required", "drm_protected" ->
                            "This video requires access through YouTube."
                        else -> "Couldn’t load this video. Try again later."
                    }
                }
                // Never load the source webpage as a substitute for a video stream.
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (e: Exception) {
            currentCoroutineContext().ensureActive()
            if (!surfaceMayControl() || attempt != resolveAttempt || (resolverSession != null &&
                    resolverSession != MobsterSession.sessionGeneration.value)) return@LaunchedEffect
            android.util.Log.e("MobsterPlayer", "Playback URL resolution failed host=${runCatching { Uri.parse(pageUrl).host }.getOrNull() ?: "unknown"} error=${e.javaClass.simpleName}")
            val detail = e.message ?: "Could not resolve this video."
            if (isTransientPlaybackResolutionFailure(detail) && automaticNetworkRecoveryAttempts < 2) {
                automaticNetworkRecoveryAttempts++
                error = "Retrying stream resolution…"
                delay(350L * automaticNetworkRecoveryAttempts)
                resolveAttempt += 1
                return@LaunchedEffect
            }
            error = detail
            // Keep the failure visible; a webpage is not a playable video.
        }
    }

    val staleNativeSession = MediaPlaybackCache.isAccountScoped(pageUrl) &&
        resolvedNativeSession != null && resolvedNativeSession != currentNativeSession
    val resolved = !inlineSuppressed && !staleNativeSession && resolvedAttempt == resolveAttempt &&
        (attachedExistingSource || streamUrl.isNotBlank() || (videoTrackUrl.isNotBlank() && audioTrackUrl.isNotBlank()))
    if (!resolved) {
        Box(
            modifier.fillMaxSize().background(androidx.compose.ui.graphics.Color.Black),
            contentAlignment = Alignment.Center
        ) {
            MobsterVideoPoster(pageUrl, thumbnailUrl, contentDescription = mediaTitle,
                modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
            if (inlineSuppressed) {
                // The watch host owns playback. Keep the underlying card as a poster.
            } else if (error.isBlank() && !staleNativeSession) {
                androidx.compose.material3.CircularProgressIndicator()
            } else {
                Box(Modifier.matchParentSize().background(Color.Black.copy(alpha = .72f)))
                Column(
                    Modifier.fillMaxWidth().padding(MobsterSpacing.md),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Text(if (staleNativeSession) "Playback account changed. Retry to reopen." else error,
                        color = Color.White, style = MaterialTheme.typography.bodyMedium,
                        maxLines = 3, overflow = TextOverflow.Ellipsis)
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        TextButton(onClick = {
                            error = ""
                            automaticNetworkRecoveryAttempts = 0
                            automaticDecoderRecoveryAttempts = 0
                            nativeRecovery.reset()
                            retryDelayMs = 0L
                            resolveAttempt += 1
                        }) { Text("Retry") }
                    }
                }
            }
            if (onMinimizeWatch != null && (presentationMotion?.progress ?: 1f) > .85f) {
                IconButton(onClick = onMinimizeWatch, modifier = Modifier.align(Alignment.TopStart)
                    .then(if (isFullscreen) Modifier else Modifier.statusBarsPadding())) {
                    Icon(Icons.Outlined.KeyboardArrowDown, if (isFullscreen) "Exit fullscreen" else "Minimize player", tint = Color.White)
                }
            } else if (onClosePlayer != null) IconButton(onClick = onClosePlayer,
                modifier = Modifier.align(Alignment.TopStart)) {
                Icon(Icons.Outlined.Close, "Close video", tint = Color.White)
            }
            if (presentationMotion == null || presentationMotion.progress > .85f) {
                IconButton(onClick = onToggleFullscreen, modifier = Modifier.align(Alignment.BottomEnd)) {
                    Icon(if (isFullscreen) Icons.Outlined.FullscreenExit else Icons.Outlined.Fullscreen,
                        if (isFullscreen) "Exit fullscreen" else "Enter fullscreen", tint = Color.White)
                }
            }
        }
    } else {
        val player = playbackBinder?.player
        if (player == null) {
            Box(modifier, contentAlignment = Alignment.Center) {
                androidx.compose.material3.CircularProgressIndicator()
            }
        } else {
        val surfaceBinder = playbackBinder
        fun ownsPlayback() = surfaceMayControl() && surfaceBinder != null && playbackBinder === surfaceBinder &&
            surfaceBinder.ownsVideo(pageUrl, contentContext) &&
            (!MediaPlaybackCache.isAccountScoped(pageUrl) ||
                resolvedNativeSession == MobsterSession.sessionGeneration.value)
        val evidenceOwner=MobsterFeedOwner.capture()
        val evidence=remember(pageUrl,contentContext,evidenceOwner) { WatchEvidenceMeter() }
        var startedEvidence by remember(pageUrl,contentContext,evidenceOwner) { mutableStateOf(false) }
        fun reportWatch(force:Boolean=false) {
            if(!evidenceOwner.matchesCurrent() || !isValidPlayerUrl(pageUrl)) return
            evidence.takeReport(force)?.let { seconds ->
                FeedEngagement.record(context,"watch_duration",pageUrl,mediaTitle,uploader,platform,
                    value=seconds,duration=(player.duration/1000L).coerceAtLeast(0L),
                    surface=recommendationSurface,thumbnail=thumbnailUrl)
            }
        }
        LaunchedEffect(player,pageUrl,contentContext,evidenceOwner) {
            evidence.discontinuity()
            var lastSavedAt=0L
            try {
                while(true) {
                    val now=SystemClock.elapsedRealtime()
                    val playing=ownsPlayback() && player.isPlaying && evidenceOwner.matchesCurrent()
                    evidence.sample(now,player.currentPosition,playing,player.playbackParameters.speed)
                    if (MobsterCommunityMedia.isReference(pageUrl))
                        nativeRecovery.sample(now, player.currentPosition, playing)
                    if(playing) {
                        if(!startedEvidence && isValidPlayerUrl(pageUrl)) {
                            startedEvidence=true
                            FeedEngagement.record(context,"watch_start",pageUrl,mediaTitle,uploader,platform,
                                surface=recommendationSurface,thumbnail=thumbnailUrl)
                        }
                        reportWatch()
                        if(!resolvedIsLive && !foregroundOnly && now-lastSavedAt>=5000L) {
                            LocalPlaybackProgressStore.save(context,localProgressKey,player.currentPosition,player.duration)
                            lastSavedAt=now
                        }
                    }
                    delay(500)
                }
            } finally {
                if(ownsPlayback()) reportWatch(true)
                nativeRecovery.interrupt()
                evidence.discontinuity()
            }
        }
        val currentEnded by rememberUpdatedState(onEnded)
        val currentPlayingChanged by rememberUpdatedState(onPlayingChanged)
        val currentPlaybackStarted by rememberUpdatedState(onPlaybackStarted)
        val currentProgress by rememberUpdatedState(onProgress)
        val currentVideoAspect by rememberUpdatedState(onVideoAspect)
        fun publishVideoAspect(size: androidx.media3.common.VideoSize) {
            if (ownsPlayback() && size.width > 0 && size.height > 0) {
                currentVideoAspect(mobsterWatchAspect(size.width, size.height, size.pixelWidthHeightRatio))
            }
        }
        var playerFailure by remember(pageUrl) { mutableStateOf("") }
        DisposableEffect(player, pageUrl, contentContext, evidenceOwner, streamUrl, videoTrackUrl, audioTrackUrl, subtitleConfigurations, resolveAttempt, attachedExistingSource) {
            val listener = object : Player.Listener {
                override fun onVideoSizeChanged(videoSize: androidx.media3.common.VideoSize) {
                    publishVideoAspect(videoSize)
                }
                override fun onRenderedFirstFrame() {
                    if (!ownsPlayback()) return
                    publishVideoAspect(player.videoSize)
                    firstFrameRendered = true
                    playbackBuffering = false
                    // The service restores the playhead before prepare; never seek after the first frame.
                    val now = SystemClock.elapsedRealtime()
                    val host = runCatching { Uri.parse(pageUrl).host.orEmpty() }.getOrDefault("unknown")
                    android.util.Log.i(
                        "MobsterPlaybackMetrics",
                        "stage=first_frame surface=$recommendationSurface host=$host " +
                            "source_to_frame_ms=" +
                            (now - mediaSourceSubmittedAtMs).takeIf { mediaSourceSubmittedAtMs > 0L } +
                            " resolve_to_frame_ms=" +
                            (now - resolveCompletedAtMs).takeIf { resolveCompletedAtMs > 0L }
                    )
                }
                override fun onPositionDiscontinuity(oldPosition:Player.PositionInfo,newPosition:Player.PositionInfo,reason:Int) {
                    if (!ownsPlayback()) return
                    nativeRecovery.interrupt()
                    evidence.discontinuity()
                }
                override fun onIsPlayingChanged(isPlaying: Boolean) {
                    if (!ownsPlayback()) return
                    if(!isPlaying) { reportWatch(true); evidence.discontinuity() }
                    currentPlayingChanged(player.playWhenReady && player.playbackState != Player.STATE_ENDED)
                    if (isPlaying) currentPlaybackStarted()
                }
                override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
                    if (ownsPlayback()) currentPlayingChanged(playWhenReady && player.playbackState != Player.STATE_ENDED)
                }
                override fun onPlaybackStateChanged(playbackState: Int) {
                    if (!ownsPlayback()) return
                    playbackBuffering = playbackState == Player.STATE_BUFFERING
                    currentPlayingChanged(player.playWhenReady && playbackState != Player.STATE_ENDED)
                    if (playbackState == Player.STATE_ENDED) {
                        if (!resolvedIsLive && !foregroundOnly) {
                            LocalPlaybackProgressStore.save(
                                context, localProgressKey, player.duration, player.duration, completed = true
                            )
                        }
                        reportWatch(true)
                        if (!resolvedIsLive && !player.isCurrentMediaItemLive && evidenceOwner.matchesCurrent() &&
                            isValidPlayerUrl(pageUrl) && evidence.takeCompletion(player.duration))
                            FeedEngagement.record(context, "watch_complete", pageUrl, mediaTitle,
                                uploader, platform, duration = (player.duration / 1000L).coerceAtLeast(0L),
                                surface = recommendationSurface, thumbnail = thumbnailUrl)
                        currentEnded?.invoke()
                    }
                }
                override fun onPlayerError(playbackError: androidx.media3.common.PlaybackException) {
                    if (!ownsPlayback()) return
                    // Do not log source URLs: signed CDN URLs may contain temporary tokens.
                    android.util.Log.e(
                        "MobsterPlayer",
                        "Media3 error=${playbackError.errorCodeName} code=${playbackError.errorCode}"
                    )
                    // Keep retry state outside the resolved UI; it is removed while resolving.
                    recoveryPlayWhenReady = player.playWhenReady
                    recoveryVolume = player.volume
                    recoveryParameters = player.trackSelectionParameters
                    if (!player.isCurrentMediaItemLive) {
                        pendingQualitySeekPositionMs = player.currentPosition.coerceAtLeast(0L)
                    }
                    firstFrameRendered = false
                    playbackBuffering = false
                    val causes = generateSequence(playbackError as Throwable?) { it.cause }
                        .take(12).toList()
                    val causeSummary = causes.joinToString(" | ") { cause ->
                        cause.javaClass.simpleName
                    }
                    android.util.Log.w("MobsterPlayer", "Playback cause chain: " + causeSummary)
                    val recoverableNetworkFailure =
                        playbackError.errorCodeName.contains("NETWORK", ignoreCase = true) ||
                        causes.any { cause ->
                            val name = cause.javaClass.simpleName
                            name.contains("HttpDataSource", ignoreCase = true) ||
                                name.contains("InvalidResponseCode", ignoreCase = true) ||
                                name.contains("Cronet", ignoreCase = true) ||
                                name.contains("NetworkException", ignoreCase = true) ||
                                name.contains("QuicException", ignoreCase = true) ||
                                name.contains("UrlRequestException", ignoreCase = true) ||
                                name in setOf("UnknownHostException", "SocketTimeoutException",
                                    "InterruptedIOException", "ConnectException", "NoRouteToHostException")
                        }
                    val decoderFailure =
                        playbackError.errorCodeName.contains("DECOD", ignoreCase = true) ||
                        causes.any { cause ->
                            val name = cause.javaClass.simpleName
                            name.contains("MediaCodec", ignoreCase = true) ||
                                name.contains("Decoder", ignoreCase = true) ||
                                name.contains("VideoRenderer", ignoreCase = true)
                        }
                    val adaptiveManifest = resolvedMimeType.contains("mpegurl", true) ||
                        resolvedMimeType.contains("dash", true) ||
                        streamUrl.substringBefore('?').endsWith(".m3u8", true) ||
                        streamUrl.substringBefore('?').endsWith(".mpd", true)
                    val nextProgressiveHeight = when {
                        resolvedHeight > 720 -> 720
                        resolvedHeight > 480 -> 480
                        resolvedHeight > 360 -> 360
                        resolvedHeight > 240 -> 240
                        else -> 0
                    }
                    // Native grant refresh must preserve the selected mode. Retry
                    // adaptive once, then use the original if HLS itself fails.
                    if (MobsterCommunityMedia.isReference(pageUrl) &&
                        nativeRecovery.attempts < 2 && (recoverableNetworkFailure ||
                            decoderFailure || adaptiveManifest ||
                            player.currentMediaItem?.localConfiguration?.uri?.let(MobsterCommunityMedia::isAdaptiveUri) == true)) {
                        val currentQuality = resolvedNativeQuality ?: if (
                            player.currentMediaItem?.localConfiguration?.uri?.let(MobsterCommunityMedia::isAdaptiveUri) == true
                        ) MobsterCommunityMedia.AUTO_QUALITY else 0
                        requestedNativeQuality = nativeRecovery.nextQuality(currentQuality, decoderFailure)
                            ?: return
                        error = "Refreshing the stream…"
                        streamUrl = ""
                        videoTrackUrl = ""
                        audioTrackUrl = ""
                        attachedExistingSource = false
                        resolveAttempt += 1
                        return
                    }
                    val shouldRefreshNetwork = recoverableNetworkFailure && automaticNetworkRecoveryAttempts < 2 &&
                        !MobsterCommunityMedia.isReference(pageUrl)
                    val shouldRefreshDecoder = decoderFailure && automaticDecoderRecoveryAttempts < 1 &&
                        !MobsterCommunityMedia.isReference(pageUrl)
                    val mediaItemIsLive = resolvedIsLive ||
                        (player.isCommandAvailable(Player.COMMAND_GET_CURRENT_MEDIA_ITEM) &&
                            player.isCurrentMediaItemLive)
                    if (shouldRefreshNetwork && mediaItemIsLive) {
                        val nextAttempt = automaticNetworkRecoveryAttempts + 1
                        retryDelayMs = (1_000L shl (nextAttempt - 1).coerceIn(0, 3))
                            .coerceAtMost(8_000L)
                    }
                    if (shouldRefreshNetwork || shouldRefreshDecoder) {
                        // HLS/DASH already adapt through Media3. For a known fixed
                        // progressive rendition, retry with the next lower real
                        // format ceiling rather than repeatedly requesting the same file.
                        if (shouldRefreshNetwork &&
                            (!adaptiveManifest || preferredMaxVideoHeight > 0) &&
                            nextProgressiveHeight > 0
                        ) {
                            android.util.Log.i(
                                "MobsterPlaybackMetrics",
                                "progressive_recovery from_height=$resolvedHeight max_height=$nextProgressiveHeight"
                            )
                            preferredMaxVideoHeight = nextProgressiveHeight
                        }
                        // Permit at most two retries per failure class. This covers
                        // expiring CDN URLs and transient segment failures without
                        // creating an unbounded resolve/reprepare loop.
                        if (shouldRefreshNetwork) automaticNetworkRecoveryAttempts++
                        if (shouldRefreshDecoder) {
                            automaticDecoderRecoveryAttempts++
                            preferAvcOnNextResolve = true
                        }
                        playerFailure = ""
                        error = if (shouldRefreshDecoder) {
                            "Trying a compatible video stream…"
                        } else {
                            "Refreshing the stream…"
                        }
                        streamUrl = ""
                        videoTrackUrl = ""
                        audioTrackUrl = ""
                        attachedExistingSource = false
                        resolveAttempt += 1
                    } else {
                        playerFailure = playbackError.message ?: "This video could not continue playing."
                        streamUrl = ""
                        videoTrackUrl = ""
                        audioTrackUrl = ""
                        attachedExistingSource = false
                        error = when {
                            decoderFailure -> "The device could not decode this video stream. Try another available quality or source."
                            recoverableNetworkFailure -> "The stream connection failed again. Check the connection and retry."
                            else -> playerFailure
                        }
                    }
                }
            }
            player.addListener(listener)
            try {
                if (!surfaceMayControl()) {
                    // A watch host opened after resolution but before this effect ran.
                    // Its ownership must win even before the next recomposition.
                } else if (attachedExistingSource) {
                    if (playbackBinder?.canAttachVideo(pageUrl, contentContext) != true) {
                        attachedExistingSource = false
                        resolveAttempt += 1
                    } else {
                        publishVideoAspect(player.videoSize)
                        currentPlayingChanged(player.playWhenReady && player.playbackState != Player.STATE_ENDED)
                        if (player.isPlaying) currentPlaybackStarted()
                    }
                } else if (Uri.parse(pageUrl).scheme in setOf("file", "content")) {
                    playbackBinder?.playLocalMedia(Uri.parse(pageUrl), mediaTitle, pageUrl,
                        startPositionMs = pendingQualitySeekPositionMs,
                        offlineProgressKey = offlineProgressKey,
                        startPlaying = (recoveryPlayWhenReady ?: true) && lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED))
                } else {
                    mediaSourceSubmittedAtMs = SystemClock.elapsedRealtime()
                    playbackBinder?.submitVideo(context, VideoSource(
                        pageUrl, mediaTitle, thumbnailUrl, contentContext, resolvedMimeType,
                        streamUrl, httpHeaders, videoTrackUrl, videoHeaders, audioTrackUrl,
                        audioHeaders, subtitleConfigurations, resolvedNativeSession, nativeHlsDeadlineMs
                    ), forceSourceReplacement = resolveAttempt > 0,
                        startPositionMs = pendingQualitySeekPositionMs.takeUnless { resolvedIsLive },
                        startPlaying = (recoveryPlayWhenReady ?: true) && lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED),
                        resumeSavedPosition = !resolvedIsLive && !foregroundOnly)
                }
                if (!attachedExistingSource && ownsPlayback()) {
                    recoveryParameters?.let { player.trackSelectionParameters = it }
                    recoveryVolume?.let { player.volume = it }
                    pendingQualitySeekPositionMs = null
                }
            } catch (playbackError: Exception) {
                android.util.Log.e("MobsterPlayer", "Could not prepare media source host=${runCatching { Uri.parse(pageUrl).host }.getOrNull() ?: "unknown"} error=${playbackError.javaClass.simpleName}")
                error = playbackError.message ?: "This video could not be prepared."
                attachedExistingSource = false
                resolvedAttempt = -1
            }
            onDispose {
                if (!foregroundOnly && !resolvedIsLive && ownsPlayback()) {
                    LocalPlaybackProgressStore.save(
                        context,
                        localProgressKey,
                        player.currentPosition,
                        player.duration,
                        completed = player.playbackState == Player.STATE_ENDED
                    )
                }
                player.removeListener(listener)
                // The service owns the player; keep it alive for background playback.
            }
        }
        var muted by remember(pageUrl) { mutableStateOf(autoplayMuted) }
        var ownsCurrentMedia by remember(player, pageUrl) { mutableStateOf(ownsPlayback()) }
        var subtitlesEnabled by remember(player, pageUrl) { mutableStateOf(player.currentTracks.groups.any { it.type == C.TRACK_TYPE_TEXT && it.isSelected }) }
        fun supportedTracks(type: Int): Int = player.currentTracks.groups.filter { it.type == type }
            .sumOf { group -> (0 until group.length).count { group.isTrackSupported(it) } }
        var supportedSubtitleTracks by remember(player, pageUrl) { mutableIntStateOf(supportedTracks(C.TRACK_TYPE_TEXT)) }
        var supportedVideoTracks by remember(player, pageUrl) { mutableIntStateOf(supportedTracks(C.TRACK_TYPE_VIDEO)) }
        var showQualityDialog by remember(pageUrl) { mutableStateOf(false) }
        var showSubtitleSheet by remember(pageUrl) { mutableStateOf(false) }
        DisposableEffect(player, pageUrl, contentContext) {
            val trackListener = object : Player.Listener {
                override fun onEvents(player: Player, events: Player.Events) {
                    ownsCurrentMedia = ownsPlayback()
                    if (ownsCurrentMedia) {
                        subtitlesEnabled = player.currentTracks.groups.any { it.type == C.TRACK_TYPE_TEXT && it.isSelected }
                        supportedSubtitleTracks = supportedTracks(C.TRACK_TYPE_TEXT)
                        supportedVideoTracks = supportedTracks(C.TRACK_TYPE_VIDEO)
                        muted = player.volume == 0f
                    } else {
                        supportedSubtitleTracks = 0
                        supportedVideoTracks = 0
                    }
                }
            }
            ownsCurrentMedia = ownsPlayback()
            player.addListener(trackListener)
            onDispose { player.removeListener(trackListener) }
        }
        LaunchedEffect(ownsCurrentMedia) {
            if (!ownsCurrentMedia) {
                showQualityDialog = false
                showSubtitleSheet = false
            }
        }
        LaunchedEffect(player, pageUrl, contentContext, autoplayMuted, attachedExistingSource) {
            if (ownsPlayback()) {
                if (attachedExistingSource || recoveryVolume != null) muted = player.volume == 0f
                else {
                    muted = autoplayMuted
                    player.volume = if (autoplayMuted) 0f else 1f
                }
            }
        }
        val playerContent: @Composable (Modifier) -> Unit = { surfaceModifier ->
        if (playerFailure.isNotBlank()) {
            Box(surfaceModifier, contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(playerFailure, Modifier.padding(18.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    TextButton(onClick = {
                        playerFailure = ""
                        resolveAttempt += 1
                    }) { Text("Retry playback") }
                }
            }
        } else {
            var resize by remember(player, pageUrl) { mutableIntStateOf(androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT) }
            var zoomScale by remember(player, pageUrl) { mutableFloatStateOf(1f) }
            LaunchedEffect(isFullscreen) {
                if (!isFullscreen) {
                    zoomScale = 1f
                    resize = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                }
            }
            var speed by remember(player) { mutableFloatStateOf(player.playbackParameters.speed) }
            var showSpeedSheet by remember(pageUrl) { mutableStateOf(false) }
            LaunchedEffect(ownsCurrentMedia) { if (!ownsCurrentMedia) showSpeedSheet = false }
            var currentPosition by remember(player) { mutableStateOf(player.currentPosition.coerceAtLeast(0L)) }
            var totalDuration by remember(player) { mutableStateOf(player.duration.takeIf { it > 0L } ?: 0L) }
            var isLiveStream by remember(player) {
                mutableStateOf(
                    player.isCommandAvailable(Player.COMMAND_GET_CURRENT_MEDIA_ITEM) &&
                        player.isCurrentMediaItemLive
                )
            }
            var canSeekToLive by remember(player) {
                mutableStateOf(player.isCommandAvailable(Player.COMMAND_SEEK_TO_DEFAULT_POSITION))
            }
            var playerIsPlaying by remember(player) { mutableStateOf(player.playWhenReady && player.playbackState != Player.STATE_ENDED) }
            var scrubbing by remember(player, pageUrl) { mutableStateOf(false) }
            var speedBoost by remember(player, pageUrl) { mutableStateOf(false) }
            val controlsVisibility = rememberMobsterPlayerControlsVisibility(player, playerIsPlaying, isFullscreen,
                holdVisible = scrubbing || playbackBuffering || speedBoost)
            val fullscreenControlsVisible = ownsCurrentMedia && controlsVisibility.visible &&
                (presentationMotion?.progress ?: 1f) > .85f
            fun revealFullscreenControls() {
                controlsVisibility.reveal()
            }
            LaunchedEffect(gestureFeedbackVersion) {
                if (gestureMessage.endsWith("⏩⏩") || gestureMessage.endsWith("⏪⏪")) {
                    delay(700)
                    gestureMessage = ""
                }
            }
            LaunchedEffect(player, pageUrl, contentContext) {
                var lastProgressCallbackSecond = -1L
                while (true) {
                    ownsCurrentMedia = ownsPlayback()
                    if (!ownsCurrentMedia) { delay(250); continue }
                    currentPosition = player.currentPosition.coerceAtLeast(0L)
                    totalDuration = player.duration.takeIf { it > 0L } ?: 0L
                    val progressSecond = currentPosition / 1000L
                    if (progressSecond != lastProgressCallbackSecond) {
                        currentProgress?.invoke(currentPosition, totalDuration)
                        lastProgressCallbackSecond = progressSecond
                    }
                    playerIsPlaying = player.playWhenReady && player.playbackState != Player.STATE_ENDED
                    speed = player.playbackParameters.speed
                    playbackBuffering = player.playbackState == Player.STATE_BUFFERING
                    isLiveStream = player.isCommandAvailable(Player.COMMAND_GET_CURRENT_MEDIA_ITEM) &&
                        player.isCurrentMediaItemLive
                    canSeekToLive = player.isCommandAvailable(Player.COMMAND_SEEK_TO_DEFAULT_POSITION)
                    delay(250)
                }
            }
            Box(surfaceModifier) {

                if (ownsCurrentMedia && isLiveStream) {
                    Surface(
                        modifier = Modifier.align(
                            Alignment.TopStart
                        ).zIndex(1f).padding(12.dp).then(
                            if (canSeekToLive) Modifier.clickable { if (ownsPlayback()) player.seekToDefaultPosition() }
                            else Modifier
                        ),
                        color = MobsterPalette.BrandRed,
                        contentColor = androidx.compose.ui.graphics.Color.White,
                        shape = RoundedCornerShape(50),
                        shadowElevation = 3.dp
                    ) {
                        Text(
                            if (canSeekToLive) "LIVE · TAP TO GO LIVE" else "LIVE",
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold
                        )
                    }
                }
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { ctx -> SwipeThroughMediaPlayerView(ctx).apply {
                        configureMobsterSubtitleStyle(18f)
                        useController = false
                        setShutterBackgroundColor(android.graphics.Color.BLACK)
                        setBackgroundColor(android.graphics.Color.BLACK)
                        setKeepContentOnPlayerReset(false)
                        resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                    } },
                    update = {
                        val role = if (presentationMotion != null) MobsterVideoSurface.Role.WATCH
                            else MobsterVideoSurface.Role.INLINE
                        if (ownsCurrentMedia && ownsPlayback() && (role == MobsterVideoSurface.Role.WATCH || !VideoPresentation.active)) {
                            MobsterVideoSurface.attach(it, player, role)
                        } else MobsterVideoSurface.detach(it)
                        it.resizeMode = resize
                        it.videoSurfaceView?.let { videoView ->
                            videoView.scaleX = zoomScale
                            videoView.scaleY = zoomScale
                        }
                        it.useController = false
                    },
                    onRelease = { MobsterVideoSurface.detach(it) }
                )

                // Keep the poster visible until the first decoded frame arrives.
                if (!firstFrameRendered) {
                    MobsterVideoPoster(pageUrl, thumbnailUrl, contentDescription = mediaTitle,
                        modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
                }
                if (playbackBuffering || !firstFrameRendered) {
                    Box(
                        Modifier.fillMaxSize().background(
                            androidx.compose.ui.graphics.Color.Black.copy(alpha = if (firstFrameRendered) .28f else .12f)
                        ),
                        contentAlignment = Alignment.Center
                    ) {
                        androidx.compose.material3.CircularProgressIndicator(
                            modifier = Modifier.size(36.dp),
                            color = androidx.compose.ui.graphics.Color.White,
                            strokeWidth = 3.dp
                        )
                    }
                }

                // Double-tap hit area stays clear of the bottom controls. It is a
                // transparent Compose layer, so the native PlayerView cannot swallow it.
                Box(
                    Modifier.matchParentSize()
                        .then(if (presentationMotion != null) Modifier.mobsterWatchSurfaceGestures(
                            presentationMotion, isFullscreen, watchTravelPx,
                            canControl = { ownsPlayback() },
                            onEnterFullscreen = { revealFullscreenControls(); onToggleFullscreen() },
                            onExitFullscreen = { revealFullscreenControls(); onToggleFullscreen() },
                            onMinimize = { onMinimizeWatch?.invoke() },
                            onZoom = { scale ->
                                resize = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                                zoomScale = mobsterContinuousZoom(zoomScale, scale)
                            }
                        ) else Modifier)
                        .pointerInput(player, pageUrl, isFullscreen) {
                            detectTapGestures(
                                onPress = {
                                    if (isWatchSurface) kotlinx.coroutines.coroutineScope {
                                        val temporaryRate = MobsterTemporaryVideoRate(
                                            read = { player.playbackParameters.speed },
                                            write = { if (ownsPlayback()) player.setPlaybackSpeed(it) }
                                        )
                                        val boost = launch {
                                            delay(viewConfiguration.longPressTimeoutMillis)
                                            if (ownsPlayback() && player.isPlaying && player.isCurrentMediaItemSeekable) {
                                                temporaryRate.start()
                                                speedBoost = true
                                                revealFullscreenControls()
                                            }
                                        }
                                        try { tryAwaitRelease() } finally {
                                            boost.cancel()
                                            runCatching { temporaryRate.finish() }
                                            speedBoost = false
                                        }
                                    } else tryAwaitRelease()
                                },
                                // Suppress a tap after a hold on a watch page.
                                onLongPress = if (isWatchSurface) ({ _ -> }) else null,
                                onTap = {
                                    onUserInteraction()
                                    if (controlsVisibility.visible) controlsVisibility.hide()
                                    else revealFullscreenControls()
                                },
                                onDoubleTap = { point ->
                                    onUserInteraction()
                                    revealFullscreenControls()
                                    if (ownsPlayback() && player.isCurrentMediaItemSeekable) {
                                        val forward = point.x >= size.width / 2f
                                        val target = mobsterSeekTarget(player.currentPosition, player.duration, if (forward) 10_000L else -10_000L)
                                        player.seekTo(target)
                                        currentPosition = target
                                        val direction = if (forward) "⏩⏩" else "⏪⏪"
                                        val previous = gestureMessage.takeIf { it.endsWith(direction) }
                                            ?.substringBefore("s")?.toIntOrNull() ?: 0
                                        gestureMessage = "${(previous + 10).coerceAtMost(600)}s $direction"
                                        gestureFeedbackVersion++
                                    }
                                }
                            )
                        }
                )

                // Keep the two minimal controls and hairline seek track available
                // over the poster as well as after the first decoded frame.
                MobsterPlayerTopActions(
                    controlsVisible = fullscreenControlsVisible,
                    captionsEnabled = subtitlesEnabled,
                    showPlayerMenu = ownsCurrentMedia && showPlayerMenu && (isFullscreen || presentationMotion != null),
                    showCaptions = ownsCurrentMedia && isWatchSurface && supportedSubtitleTracks > 0,
                    onToggleCaptions = {
                        revealFullscreenControls()
                        runCatching {
                            val hasTextTracks = player.currentTracks.groups.any { group ->
                                group.type == C.TRACK_TYPE_TEXT && group.isSupported && group.length > 0
                            }
                            if (!hasTextTracks) {
                                Toast.makeText(context, "No subtitles available for this video.", Toast.LENGTH_SHORT).show()
                            } else {
                                val nextEnabled = !subtitlesEnabled
                                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, !nextEnabled).build()
                                subtitlesEnabled = nextEnabled
                            }
                        }.onFailure { error ->
                            android.util.Log.e("MobsterPlayer", "Could not toggle subtitles type=${error.javaClass.simpleName}")
                            Toast.makeText(context, "Subtitle controls are temporarily unavailable.", Toast.LENGTH_SHORT).show()
                        }
                    },
                    onOpenMenu = { revealFullscreenControls() },
                    modifier = Modifier.align(Alignment.TopEnd).then(if (isFullscreen) Modifier else Modifier.statusBarsPadding()).padding(4.dp).zIndex(2f),
                    menuContent = { closeMenu ->
                        Text("Player options", Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                            style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
                        if (isValidPlayerUrl(pageUrl) || supportedVideoTracks > 1) DropdownMenuItem(
                            text = { Text("Video quality") },
                            onClick = {
                                closeMenu()
                                if (ownsPlayback()) showQualityDialog = true
                            }
                        )
                        if (supportedSubtitleTracks > (if (isWatchSurface) 1 else 0)) DropdownMenuItem(
                            text = { Text("Subtitles") },
                            leadingIcon = { Icon(Icons.Outlined.ClosedCaption, null) },
                            onClick = {
                                closeMenu()
                                if (ownsPlayback()) {
                                    val available = player.currentTracks.groups.any { group ->
                                        group.type == C.TRACK_TYPE_TEXT && group.isSupported && group.length > 0
                                    }
                                    if (available) showSubtitleSheet = true
                                    else Toast.makeText(context, "No subtitles available", Toast.LENGTH_SHORT).show()
                                }
                            }
                        )
                        DropdownMenuItem(text = { Text("Playback speed") },
                            trailingIcon = { Text("${speed}×", color = MaterialTheme.colorScheme.onSurfaceVariant) },
                            onClick = { closeMenu(); if (ownsPlayback()) showSpeedSheet = true })
                        DropdownMenuItem(text = {
                            Text(if (resize == androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT && zoomScale == 1f)
                                "Zoom to fill" else "Fit to screen")
                        }, onClick = {
                            val fill = resize == androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT && zoomScale == 1f
                            zoomScale = 1f
                            resize = if (fill) androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_ZOOM
                            else androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_FIT
                            closeMenu()
                        })
                        DropdownMenuItem(
                            text = { Text(if (muted) "Unmute" else "Mute") },
                            leadingIcon = { Icon(if (muted) Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp, null) },
                            onClick = {
                                closeMenu()
                                if (ownsPlayback()) {
                                    muted = player.volume > 0f
                                    player.volume = if (muted) 0f else 1f
                                }
                            }
                        )
                        if (isFullscreen && !isLiveStream && isValidPlayerUrl(pageUrl)) {
                            DropdownMenuItem(
                                text = { Text("Comments") },
                                onClick = { closeMenu(); if (ownsPlayback()) discussionOpen = true }
                            )
                        }
                        if (isFullscreen && !isLiveStream && !NativePlaybackAccess.requiresAuthorizedStream(pageUrl) &&
                            ((isValidPlayerUrl(pageUrl) && !MobsterCommunityMedia.isReference(pageUrl)) || allowNativeDownload)) {
                            DropdownMenuItem(
                                text = { Text("Download") },
                                leadingIcon = { Icon(Icons.Outlined.Download, null) },
                                onClick = { closeMenu(); onDownload() }
                            )
                        }
                    }
                )
                if (fullscreenControlsVisible && onClosePlayer != null) {
                    IconButton(onClick = onClosePlayer,
                        modifier = Modifier.align(Alignment.TopStart).padding(4.dp)) {
                        Icon(Icons.Outlined.Close, "Close video", tint = Color.White)
                    }
                }
                if (showSpeedSheet && ownsCurrentMedia) ModalBottomSheet(
                    onDismissRequest = { showSpeedSheet = false },
                    containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
                    contentColor = MaterialTheme.colorScheme.onBackground
                ) {
                    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                        .padding(horizontal = 20.dp, vertical = 8.dp)) {
                        Text("Playback speed", style = MaterialTheme.typography.titleLarge)
                        listOf(.5f, .75f, 1f, 1.25f, 1.5f, 1.75f, 2f).forEach { rate ->
                            val label = "${rate}×"
                            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable {
                                if (ownsPlayback()) { player.setPlaybackSpeed(rate); speed = rate }
                                showSpeedSheet = false
                            }, verticalAlignment = Alignment.CenterVertically) {
                                MobsterChoiceMark(speed == rate)
                                Spacer(Modifier.width(16.dp))
                                Column {
                                    Text(label, style = MaterialTheme.typography.titleMedium)
                                    if (rate == 1f) Text("Normal", style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                        Spacer(Modifier.height(16.dp))
                    }
                }
                MobsterPlayerChrome(
                    mediaTitle = mediaTitle,
                    onBackOrMinimize = if (isWatchSurface) onMinimizeWatch else null,
                    onNext = onNextVideo,
                    isFullscreen = isFullscreen,
                    controlsVisible = fullscreenControlsVisible,
                    isPlaying = playerIsPlaying,
                    positionMs = currentPosition,
                    durationMs = totalDuration,
                    isLive = isLiveStream,
                    seekEnabled = player.isCurrentMediaItemSeekable,
                    onScrubbingChanged = { active ->
                        scrubbing = active
                        revealFullscreenControls()
                    },
                    playbackFeedback = playbackFeedback,
                    gestureFeedback = if (speedBoost) "2× speed" else gestureMessage,
                    onPlayPause = {
                        revealFullscreenControls()
                        if (ownsPlayback() && player.playWhenReady && player.playbackState != Player.STATE_ENDED) {
                            player.pause()
                            showPlaybackFeedback("pause")
                        } else if (ownsPlayback()) {
                            if (player.playbackState == Player.STATE_ENDED) {
                                player.seekTo(0L)
                                currentPosition = 0L
                            }
                            player.play()
                            showPlaybackFeedback("play")
                        }
                    },
                    onToggleFullscreen = {
                        revealFullscreenControls()
                        onToggleFullscreen()
                    },
                    onSeek = { target ->
                        revealFullscreenControls()
                        if (ownsPlayback() && player.isCurrentMediaItemSeekable) {
                            player.seekTo(target)
                            currentPosition = target
                        }
                    },
                    modifier = Modifier.fillMaxSize()
                )
        }
        }
        }
        // Keep one PlayerView/AndroidView in the same Compose position.
        // Moving it into a Dialog on fullscreen entry disposed the compact view
        // and created a second native view, which could flash white or lose its
        // rendered surface while the same ExoPlayer instance was being reused.
        // The parent already expands this surface to the full window in
        // fullscreen mode, so only its modifier needs to change.
        playerContent(
            if (isFullscreen) {
                Modifier.fillMaxSize().background(androidx.compose.ui.graphics.Color.Black)
            } else {
                modifier
            }
        )
        if (showQualityDialog && ownsCurrentMedia && MobsterCommunityMedia.isReference(pageUrl)) {
            MobsterNativeQualitySheet(pageUrl, onDismiss = { showQualityDialog = false },
                selectedQuality = resolvedNativeQuality ?: if (
                    player.currentMediaItem?.localConfiguration?.uri?.let(MobsterCommunityMedia::isAdaptiveUri) == true
                ) MobsterCommunityMedia.AUTO_QUALITY else null) { raw ->
                if (!ownsPlayback()) return@MobsterNativeQualitySheet
                recoveryPlayWhenReady = player.playWhenReady
                recoveryVolume = player.volume
                recoveryParameters = player.trackSelectionParameters.buildUpon()
                    .clearOverridesOfType(C.TRACK_TYPE_VIDEO)
                    .setMaxVideoSize(Int.MAX_VALUE, Int.MAX_VALUE)
                    .setMaxVideoBitrate(Int.MAX_VALUE)
                    .build()
                pendingQualitySeekPositionMs = player.currentPosition.coerceAtLeast(0L)
                nativeQualityOverride = raw
                requestedNativeQuality = JSONObject(raw).optInt("selected_quality",0)
                nativeRecovery.reset()
                preferredMaxVideoHeight = 0
                showQualityDialog = false
                resolveAttempt += 1
            }
        } else if (showQualityDialog && ownsCurrentMedia) {
            ModalBottomSheet(onDismissRequest = { showQualityDialog = false },
                containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
                contentColor = MaterialTheme.colorScheme.onBackground) {
                Text("Video quality", Modifier.padding(16.dp), style = MaterialTheme.typography.titleLarge)
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        listOf(
                            "Auto" to 0,
                            "1080p" to 1080,
                            "720p" to 720,
                            "480p" to 480,
                            "360p" to 360
                        ).forEach { (label, height) ->
                            TextButton(
                                onClick = {
                                    showQualityDialog = false
                                    if (!ownsPlayback()) return@TextButton
                                    val maxWidth = when (height) {
                                        1080 -> 1920
                                        720 -> 1280
                                        480 -> 854
                                        360 -> 640
                                        else -> Int.MAX_VALUE
                                    }
                                    runCatching {
                                        player.trackSelectionParameters =
                                            player.trackSelectionParameters.buildUpon()
                                                .setMaxVideoSize(maxWidth, if (height == 0) Int.MAX_VALUE else height)
                                                .build()
                                        val availableVideoTracks = player.currentTracks.groups
                                            .filter { it.type == C.TRACK_TYPE_VIDEO && it.isSupported }
                                            .sumOf { it.length }
                                        if (availableVideoTracks <= 1 && isValidPlayerUrl(pageUrl) && !MobsterCommunityMedia.isReference(pageUrl)) {
                                            recoveryPlayWhenReady = player.playWhenReady
                                            recoveryVolume = player.volume
                                            recoveryParameters = player.trackSelectionParameters
                                            pendingQualitySeekPositionMs = player.currentPosition.coerceAtLeast(0L)
                                            preferredMaxVideoHeight = height
                                            resolveAttempt += 1
                                        }
                                        Toast.makeText(
                                            context,
                                            if (height == 0) "Using automatic quality." else "Applying up to $label…",
                                            Toast.LENGTH_SHORT
                                        ).show()
                                    }.onFailure { error ->
                                        android.util.Log.e("MobsterPlayer", "Quality change failed", error)
                                        Toast.makeText(context, "Couldn't change video quality.", Toast.LENGTH_SHORT).show()
                                    }
                                },
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).padding(horizontal = 8.dp),
                                    verticalAlignment = Alignment.CenterVertically) {
                                    val actualMax = player.trackSelectionParameters.maxVideoHeight
                                    MobsterChoiceMark(if (height == 0) actualMax == Int.MAX_VALUE else actualMax == height)
                                    Column(Modifier.padding(start = 12.dp)) {
                                        Text(label, style = MaterialTheme.typography.titleMedium)
                                        if (height == 0) Text("Recommended", style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                        }
                    }
            }
        }
        if (showSubtitleSheet && ownsCurrentMedia) {
            ModalBottomSheet(onDismissRequest = { showSubtitleSheet = false },
                containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
                contentColor = MaterialTheme.colorScheme.onBackground) {
                Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp, vertical = 8.dp)) {
                    Text("Subtitle track", style = MaterialTheme.typography.titleLarge)
                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable {
                        if (ownsPlayback()) {
                            runCatching {
                                player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                    .clearOverridesOfType(C.TRACK_TYPE_TEXT)
                                    .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, true).build()
                                subtitlesEnabled = false
                            }.onFailure { Toast.makeText(context, "Couldn't change subtitles.", Toast.LENGTH_SHORT).show() }
                        }
                        showSubtitleSheet = false
                    }, verticalAlignment = Alignment.CenterVertically) {
                        MobsterChoiceMark(!subtitlesEnabled)
                        Spacer(Modifier.width(16.dp))
                        Text("Off", style = MaterialTheme.typography.titleMedium)
                    }
                    player.currentTracks.groups.filter { it.type == C.TRACK_TYPE_TEXT && it.isSupported }
                        .forEachIndexed { groupIndex, group ->
                            for (trackIndex in 0 until group.length) if (group.isTrackSupported(trackIndex)) {
                                val format = group.getTrackFormat(trackIndex)
                                val selected = subtitlesEnabled && group.isTrackSelected(trackIndex)
                                val label = format.label?.takeIf { it.isNotBlank() }
                                    ?: format.language?.takeIf { it.isNotBlank() && it != "und" }
                                        ?.let { java.util.Locale.forLanguageTag(it).displayLanguage }
                                    ?: "Track ${groupIndex + 1}.${trackIndex + 1}"
                                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable {
                                    if (ownsPlayback() && player.currentTracks.groups.any {
                                            it.mediaTrackGroup == group.mediaTrackGroup &&
                                                trackIndex < it.length && it.isTrackSupported(trackIndex)
                                        }) {
                                        runCatching {
                                            player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
                                                .setTrackTypeDisabled(C.TRACK_TYPE_TEXT, false)
                                                .setOverrideForType(androidx.media3.common.TrackSelectionOverride(
                                                    group.mediaTrackGroup, trackIndex)).build()
                                            subtitlesEnabled = true
                                        }.onFailure { Toast.makeText(context, "Couldn't change subtitles.", Toast.LENGTH_SHORT).show() }
                                    }
                                    showSubtitleSheet = false
                                }, verticalAlignment = Alignment.CenterVertically) {
                                    MobsterChoiceMark(selected)
                                    Spacer(Modifier.width(16.dp))
                                    Column {
                                        Text(label, style = MaterialTheme.typography.titleMedium)
                                        if (format.language != null && format.language != "und")
                                            Text(format.language.orEmpty(), style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                        }
                    Spacer(Modifier.height(16.dp))
                }
            }
        }
    }
}
}

private fun showSafeTrackSelectionDialog(
    context: Context,
    player: Player,
    trackType: Int,
    title: String,
    onUnavailable: (String) -> Unit
) {
    val availableTrackCount = runCatching {
        player.currentTracks.groups
            .filter { group -> group.type == trackType && group.isSupported }
            .sumOf { group -> group.length }
    }.getOrElse { error ->
        android.util.Log.e("MobsterPlayer", "Could not inspect $title tracks type=${error.javaClass.simpleName}")
        0
    }
    // A single video format is not a quality choice. Text tracks remain useful
    // even when there is only one, because the user may need to enable it.
    val available = if (trackType == C.TRACK_TYPE_VIDEO) {
        availableTrackCount > 1
    } else {
        availableTrackCount > 0
    }
    if (!available) {
        onUnavailable(
            when (trackType) {
                C.TRACK_TYPE_TEXT -> "No subtitles available"
                C.TRACK_TYPE_VIDEO -> "No alternate quality available"
                else -> "No alternate audio tracks available"
            }
        )
        return
    }
    runCatching {
        TrackSelectionDialogBuilder(context, title, player, trackType).build().show()
    }.onFailure { error ->
        android.util.Log.e("MobsterPlayer", "Could not open $title selector type=${error.javaClass.simpleName}")
        onUnavailable("Couldn't open $title options")
    }
}

internal fun PlayerView.configureMobsterSubtitleStyle(
    textSizeSp: Float,
    bottomPaddingFraction: Float = 0.10f
) {
    subtitleView?.apply {
        setFixedTextSize(TypedValue.COMPLEX_UNIT_SP, textSizeSp)
        setApplyEmbeddedStyles(false)
        setApplyEmbeddedFontSizes(false)
        setStyle(CaptionStyleCompat(
            android.graphics.Color.WHITE,
            android.graphics.Color.TRANSPARENT,
            android.graphics.Color.TRANSPARENT,
            CaptionStyleCompat.EDGE_TYPE_OUTLINE,
            android.graphics.Color.BLACK,
            null
        ))
        setBottomPaddingFraction(bottomPaddingFraction.coerceIn(0f, 0.25f))
    }
}

private fun isValidPlayerUrl(value: String): Boolean {
    val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return false
    return (uri.scheme.equals("https", true) || uri.scheme.equals("http", true)) && !uri.host.isNullOrBlank()
}