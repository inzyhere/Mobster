package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.os.Environment
import android.os.SystemClock
import android.view.MotionEvent
import android.widget.Toast
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.VolumeOff
import androidx.compose.material.icons.outlined.VolumeUp
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import android.webkit.WebSettings
import android.webkit.CookieManager
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.AudioAttributes
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.DefaultRenderersFactory
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.exoplayer.source.MergingMediaSource
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import androidx.work.Data
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.io.File
import java.util.UUID

private data class ShortFeedVideo(
    val url: String, val title: String, val thumbnail: String,
    val uploader: String, val platform: String, val duration: Int,
    val creatorFollowers: Long = 0L
)

private fun formatShortCount(value: Long): String = when {
    value >= 1_000_000_000L -> String.format(java.util.Locale.US, "%.1fB", value / 1_000_000_000.0)
    value >= 1_000_000L -> String.format(java.util.Locale.US, "%.1fM", value / 1_000_000.0)
    value >= 1_000L -> String.format(java.util.Locale.US, "%.1fK", value / 1_000.0)
    else -> value.toString()
}

private fun isShortFeedCandidate(url: String, duration: Int): Boolean {
    val normalized = url.lowercase()
    val explicitShortRoute = normalized.contains("/shorts/") || normalized.contains("/reel/")
    // An unknown duration on a generic video URL is ambiguous; do not show it
    // in the Shorts pager unless the source route itself identifies short-form.
    if (duration > 180) return false
    return explicitShortRoute || duration in 1..180
}

private fun readSafePlaybackHeaders(json: JSONObject?): Map<String, String> {
    if (json == null) return emptyMap()
    val allowed = setOf("user-agent", "referer", "origin", "accept", "accept-language", "cookie")
    val result = linkedMapOf<String, String>()
    val keys = json.keys()
    while (keys.hasNext()) {
        val key = keys.next()
        val value = json.optString(key).trim()
        if (key.lowercase() in allowed && value.isNotBlank() &&
            value.length <= 4096 && !value.contains('\r') && !value.contains('\n')) {
            result[key] = value
        }
    }
    return result
}

@Composable
fun ShortsFeedScreen(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var videos by remember { mutableStateOf(emptyList<ShortFeedVideo>()) }
    var loading by remember { mutableStateOf(true) }
    // Ignore stale network completions after a refresh or a newer feed request.
    var requestGeneration by remember { mutableIntStateOf(0) }
    var page by remember { mutableIntStateOf(0) }
    var hasMore by remember { mutableStateOf(true) }
    var consecutiveEmptyPages by remember { mutableIntStateOf(0) }
    var autoScroll by remember {
        mutableStateOf(context.getSharedPreferences("mobster_shorts", Context.MODE_PRIVATE)
            .getBoolean("auto_scroll", false))
    }
    val pager = rememberPagerState(pageCount = { videos.size })
    val lifecycleOwner = LocalLifecycleOwner.current
    var screenResumed by remember(lifecycleOwner) {
        mutableStateOf(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED))
    }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            when (event) {
                Lifecycle.Event.ON_RESUME -> screenResumed = true
                Lifecycle.Event.ON_PAUSE, Lifecycle.Event.ON_STOP -> screenResumed = false
                else -> Unit
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    var error by remember { mutableStateOf("") }
    var downloadTarget by remember { mutableStateOf<ShortFeedVideo?>(null) }
    var lastPage by remember { mutableIntStateOf(-1) }

    suspend fun load(nextPage: Int, append: Boolean) {
        if (loading && append) return
        val requestId = if (append) requestGeneration else ++requestGeneration
        if (!append) consecutiveEmptyPages = 0
        var retryPage: Int? = null
        val prefs = context.getSharedPreferences("mobster_shorts", Context.MODE_PRIVATE)
        val cacheKey = "shorts_page_$nextPage"
        run {
            val cached = withContext(Dispatchers.IO) { prefs.getString(cacheKey, null) }
            if (requestId != requestGeneration) return
            if (!cached.isNullOrBlank()) runCatching {
                val cachedJson = JSONObject(cached)
                // Stale-while-revalidate: show the last known Shorts page immediately,
                // then refresh it in the background instead of a blank loading screen.
                if (cachedJson.optBoolean("ok")) {
                    val array = cachedJson.optJSONArray("videos")
                    val restored = buildList {
                        if (array != null) for (i in 0 until array.length()) {
                            val item = array.optJSONObject(i) ?: continue
                            val url = item.optString("url")
                            val duration = item.optInt("duration")
                            if ((url.startsWith("https://") || url.startsWith("http://")) &&
                                isShortFeedCandidate(url, duration)) {
                                add(ShortFeedVideo(url, item.optString("title", "Short video"),
                                    item.optString("thumbnail"), item.optString("uploader"),
                                    item.optString("platform", "Video"), duration,
                                    item.optLong("channel_follower_count")))
                            }
                        }
                    }
                    if (restored.isNotEmpty()) {
                        videos = (if (append) videos + restored else restored).distinctBy { it.url }
                        page = nextPage
                        hasMore = cachedJson.optBoolean("has_more", true)
                    }
                }
            }.onFailure { android.util.Log.w("MobsterShorts", "Ignoring invalid Shorts cache", it) }
        }
        if (requestId != requestGeneration) return
        loading = true
        error = ""
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                val profile = FeedEngagement.profile(context)
                FeedEngagement.addSeenCandidates(profile, videos.map { it.url })
                Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", "popular short videos reels shorts", 12, nextPage,
                        profile.toString(), "shorts").toString()
            }
            if (requestId != requestGeneration) return
            val json = JSONObject(raw)
            if (!json.optBoolean("ok")) {
                if (consecutiveEmptyPages < 12) {
                    consecutiveEmptyPages += 1
                    retryPage = nextPage + 1
                    hasMore = true
                    error = if (videos.isEmpty()) "Searching more short-video sources…" else ""
                } else {
                    hasMore = false
                    if (videos.isEmpty()) error = json.optString("error", "Short videos are temporarily unavailable.")
                }
            } else {
                val array = json.optJSONArray("videos")
                val incoming = buildList {
                    if (array != null) for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        val duration = item.optInt("duration")
                        if ((url.startsWith("https://") || url.startsWith("http://")) &&
                            isShortFeedCandidate(url, duration)) {
                            add(ShortFeedVideo(url, item.optString("title", "Short video"),
                                item.optString("thumbnail"), item.optString("uploader"),
                                item.optString("platform", "Video"), duration,
                                item.optLong("channel_follower_count")))
                        }
                    }
                }
                val merged = (if (append) videos + incoming else incoming).distinctBy { it.url }
                val addedCount = if (append) merged.size - videos.size else merged.size
                val canRotateDiscovery = json.optBoolean("has_more", false)
                if (addedCount <= 0 && canRotateDiscovery && consecutiveEmptyPages < 12) {
                    // An exhausted/duplicate Shorts lane is not the end of the feed.
                    // Advance through the next topic/offset lanes automatically.
                    consecutiveEmptyPages += 1
                    retryPage = nextPage + 1
                    hasMore = true
                    error = if (videos.isEmpty()) "Finding more short videos…" else ""
                } else {
                    if (addedCount > 0) consecutiveEmptyPages = 0
                    videos = merged
                    page = nextPage
                    hasMore = canRotateDiscovery && (addedCount > 0 || consecutiveEmptyPages < 12)
                    val durableItems = JSONArray().apply {
                        merged.takeLast(400).forEach { item ->
                            put(JSONObject().put("url", item.url).put("title", item.title)
                                .put("thumbnail", item.thumbnail).put("uploader", item.uploader)
                                .put("platform", item.platform).put("duration", item.duration)
                                .put("channel_follower_count", item.creatorFollowers))
                        }
                    }
                    prefs.edit().putInt("last_page", nextPage)
                        .putString("shorts_items", durableItems.toString())
                        .putString(cacheKey, raw)
                        .putLong(cacheKey + "_at", System.currentTimeMillis()).apply()
                    if (videos.isEmpty()) error = "No short videos are available right now. Pull to refresh."
                    if (addedCount <= 0 && canRotateDiscovery && consecutiveEmptyPages >= 12) {
                        hasMore = false
                        error = "You've reached the currently available public Shorts. Pull to refresh."
                        consecutiveEmptyPages = 0
                    }
                }
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (t: Throwable) {
            if (requestId == requestGeneration && videos.isEmpty()) error = "Couldn't load short videos. Check your connection and retry."
            android.util.Log.e("MobsterShorts", "Short feed failed", t)
        } finally {
            if (requestId == requestGeneration) {
                loading = false
                retryPage?.let { followingPage ->
                    scope.launch {
                        delay(220)
                        if (requestId == requestGeneration && !loading) load(followingPage, true)
                    }
                }
            }
        }
    }

    LaunchedEffect(screenResumed) {
        if (!screenResumed) return@LaunchedEffect
        val prefs = context.getSharedPreferences("mobster_shorts", Context.MODE_PRIVATE)
        // A fresh activity/resume starts a new discovery lane instead of
        // replaying the same persisted 8–20 items from the previous session.
        val freshPage = prefs.getInt("refresh_seed", 0) + 1
        prefs.edit().putInt("refresh_seed", freshPage).apply()
        requestGeneration += 1
        videos = emptyList()
        page = freshPage
        hasMore = true
        consecutiveEmptyPages = 0
        lastPage = -1
        error = "Finding fresh Shorts across platforms…"
        loading = false
        scope.launch { runCatching { pager.scrollToPage(0) } }
        load(freshPage, false)
    }
    LaunchedEffect(pager.currentPage, videos.size, hasMore, loading) {
        val current = videos.getOrNull(pager.currentPage)
        if (current != null && lastPage != pager.currentPage) {
            if (lastPage >= 0) videos.getOrNull(lastPage)?.let { previous ->
                FeedEngagement.record(context, "swipe_away", previous.url, previous.title,
                    previous.uploader, previous.platform, duration = previous.duration.toLong(),
                    surface = "shorts", position = lastPage, thumbnail = previous.thumbnail)
            }
            FeedEngagement.record(context, "impression", current.url, current.title,
                current.uploader, current.platform, duration = current.duration.toLong(),
                surface = "shorts", position = pager.currentPage, thumbnail = current.thumbnail)
            lastPage = pager.currentPage
        }
        if (videos.isNotEmpty() && pager.currentPage >= videos.size - 4 && hasMore && !loading) {
            load(page + 1, true)
        }
    }

    Box(modifier.fillMaxSize().background(Color.Black)) {
        if (videos.isEmpty() && loading) {
            Column(Modifier.fillMaxSize().padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                repeat(2) {
                    Box(Modifier.fillMaxWidth().weight(1f).background(Color.DarkGray, RoundedCornerShape(MobsterCorners.card))) {
                        Column(Modifier.align(Alignment.BottomStart).padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Box(Modifier.fillMaxWidth(.72f).height(13.dp).background(Color.Gray, RoundedCornerShape(8.dp)))
                            Box(Modifier.fillMaxWidth(.42f).height(10.dp).background(Color.Gray, RoundedCornerShape(8.dp)))
                        }
                    }
                }
            }
        } else if (videos.isNotEmpty()) {
            VerticalPager(
                state = pager,
                modifier = Modifier.fillMaxSize(),
                beyondViewportPageCount = 1,
                userScrollEnabled = true,
                key = { index -> videos.getOrNull(index)?.url ?: "short-page-$index" }
            ) { index ->
                val video = videos[index]
                val shouldPrepare = screenResumed && index >= pager.currentPage && index <= pager.currentPage + 1
                ShortVideoPage(
                    video = video,
                    isActive = index == pager.settledPage && screenResumed,
                    shouldPrepare = shouldPrepare,
                    onEnded = {
                        FeedEngagement.record(context, "watch_complete", video.url, video.title,
                            video.uploader, video.platform, value = video.duration.toLong(),
                            duration = video.duration.toLong(), surface = "shorts", position = index, thumbnail = video.thumbnail)
                        if (autoScroll && index < videos.lastIndex) {
                            scope.launch { pager.animateScrollToPage(index + 1) }
                        }
                    },
                    onLike = { FeedEngagement.toggleReaction(context, "like", video.url, video.title, video.uploader, video.platform,
                        surface = "shorts", duration = video.duration.toLong(), thumbnail = video.thumbnail) },
                    onDislike = { FeedEngagement.toggleReaction(context, "dislike", video.url, video.title, video.uploader, video.platform,
                        surface = "shorts", duration = video.duration.toLong(), thumbnail = video.thumbnail) },
                    onSave = { FeedEngagement.toggleSaved(context, video.url, video.title, video.uploader, video.platform,
                        surface = "shorts", duration = video.duration.toLong(), thumbnail = video.thumbnail) },
                    onNotInterested = { FeedEngagement.record(context, "not_interested", video.url, video.title, video.uploader, video.platform,
                        duration = video.duration.toLong(), surface = "shorts", thumbnail = video.thumbnail) },
                    onDownload = { downloadTarget = video },
                    onOpen = {
                        context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, video.url)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, video.title)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, video.thumbnail)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, video.uploader)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, video.platform)
                            putExtra(VideoPlayerActivity.EXTRA_PLAYER_SURFACE, "shorts")
                        })
                    }
                )
            }
        } else {
            Column(Modifier.align(Alignment.Center).padding(MobsterSpacing.xl), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(error.ifBlank { "Shorts unavailable" }, color = Color.White)
                IconButton(onClick = { scope.launch { load(0, false) } }) {
                    Icon(Icons.Outlined.Refresh, contentDescription = "Retry", tint = Color.White)
                }
            }
        }

        Row(
            Modifier.align(Alignment.TopCenter).fillMaxWidth().statusBarsPadding().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text("Shorts", color = Color.White, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Spacer(Modifier.weight(1f))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Auto-scroll", color = Color.White, style = MaterialTheme.typography.labelMedium)
                Switch(checked = autoScroll, onCheckedChange = {
                    autoScroll = it
                    context.getSharedPreferences("mobster_shorts", Context.MODE_PRIVATE)
                        .edit().putBoolean("auto_scroll", it).apply()
                })
            }
        }
        if (loading && videos.isNotEmpty()) {
            LinearProgressIndicator(Modifier.align(Alignment.BottomCenter).fillMaxWidth())
        }
    }
    downloadTarget?.let { video ->
        val cookie = runCatching { CookieManager.getInstance().getCookie(video.url).orEmpty() }.getOrDefault("")
        val headers = JSONObject().apply {
            put("referer", video.url)
            put("user-agent", runCatching { WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
            if (cookie.isNotBlank()) put("cookie", cookie)
        }.toString()
        DownloadOptionsSheet(
            url = video.url,
            mediaTitle = video.title,
            onDismiss = { downloadTarget = null },
            headersJson = headers
        )
    }
}

@Composable
private fun ShortVideoPage(
    video: ShortFeedVideo, isActive: Boolean, shouldPrepare: Boolean, onEnded: () -> Unit, onLike: () -> Unit, onDislike: () -> Unit,
    onSave: () -> Unit, onNotInterested: () -> Unit, onDownload: () -> Unit, onOpen: () -> Unit
) {
    val context = LocalContext.current
    var liked by remember(video.url) { mutableStateOf(FeedEngagement.isLiked(context, video.url)) }
    var disliked by remember(video.url) { mutableStateOf(FeedEngagement.isDisliked(context, video.url)) }
    var saved by remember(video.url) { mutableStateOf(FeedEngagement.isSaved(context, video.url)) }
    var muted by remember(video.url) { mutableStateOf(false) }
    var manuallyPaused by remember(video.url) { mutableStateOf(false) }
    var showLikeBurst by remember(video.url) { mutableStateOf(false) }
    val likeBurstScale by animateFloatAsState(
        targetValue = if (showLikeBurst) 1.18f else .55f,
        label = "short-like-burst-scale"
    )
    val likeBurstAlpha by animateFloatAsState(
        targetValue = if (showLikeBurst) 1f else 0f,
        label = "short-like-burst-alpha"
    )
    LaunchedEffect(showLikeBurst) {
        if (showLikeBurst) {
            delay(720)
            showLikeBurst = false
        }
    }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        Box(
            Modifier.fillMaxSize().pointerInput(video.url, liked) {
                var lastTapTime = 0L
                var lastTapX = 0f
                var lastTapY = 0f
                awaitEachGesture {
                    val down = awaitFirstDown(
                        requireUnconsumed = false,
                        pass = PointerEventPass.Initial
                    )
                    val downX = down.position.x
                    val downY = down.position.y
                    var moved = false
                    var tapped = false
                    while (!moved && !tapped) {
                        val event = awaitPointerEvent(PointerEventPass.Final)
                        val change = event.changes.firstOrNull { it.id == down.id } ?: break
                        val dx = change.position.x - downX
                        val dy = change.position.y - downY
                        if (change.isConsumed || kotlin.math.sqrt(dx * dx + dy * dy) > viewConfiguration.touchSlop) {
                            moved = true
                        } else if (!change.pressed) {
                            tapped = true
                            val now = change.uptimeMillis
                            val distanceX = downX - lastTapX
                            val distanceY = downY - lastTapY
                            val closeToPrevious = kotlin.math.sqrt(
                                distanceX * distanceX + distanceY * distanceY
                            ) < viewConfiguration.touchSlop * 2f
                            if (lastTapTime > 0L && now - lastTapTime in 1L..300L && closeToPrevious) {
                                if (!liked) {
                                    liked = true
                                    disliked = false
                                    onLike()
                                }
                                showLikeBurst = false
                                showLikeBurst = true
                                lastTapTime = 0L
                            } else {
                                lastTapTime = now
                                lastTapX = downX
                                lastTapY = downY
                            }
                        }
                    }
                }
            }
        ) {
            ShortInlinePlayer(video, Modifier.fillMaxSize(), isActive && !manuallyPaused, shouldPrepare, muted, onEnded)
        }
        if (showLikeBurst || likeBurstAlpha > 0f) {
            Icon(
                imageVector = Icons.Filled.Favorite,
                contentDescription = "Liked",
                tint = Color(0xFFFF315D).copy(alpha = likeBurstAlpha),
                modifier = Modifier.align(Alignment.Center).size(112.dp).graphicsLayer {
                    scaleX = likeBurstScale
                    scaleY = likeBurstScale
                    alpha = likeBurstAlpha
                }
            )
        }
        IconButton(
            onClick = { manuallyPaused = !manuallyPaused },
            modifier = Modifier.align(Alignment.Center).size(64.dp)
                .background(Color.Black.copy(alpha = .38f), RoundedCornerShape(50))
        ) {
            Icon(
                imageVector = if (manuallyPaused) Icons.Outlined.PlayArrow else Icons.Outlined.Pause,
                contentDescription = if (manuallyPaused) "Play" else "Pause",
                tint = Color.White,
                modifier = Modifier.size(38.dp)
            )
        }
        Column(Modifier.align(Alignment.BottomStart).fillMaxWidth().padding(start = MobsterSpacing.md, end = 82.dp, bottom = MobsterSpacing.xxl)) {
            Text(video.platform, color = Color.White, style = MaterialTheme.typography.labelMedium)
            Text(video.title, color = Color.White, style = MaterialTheme.typography.titleMedium,
                fontWeight = FontWeight.SemiBold, maxLines = 3, overflow = TextOverflow.Ellipsis)
            Text(
                if (video.creatorFollowers > 0L) "${video.uploader} · ${formatShortCount(video.creatorFollowers)} followers"
                else video.uploader,
                color = Color.White.copy(alpha = .75f), style = MaterialTheme.typography.bodySmall
            )
        }
        Column(
            Modifier.align(Alignment.CenterEnd).padding(end = 10.dp),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            ShortActionButton(
                if (muted) Icons.Outlined.VolumeOff else Icons.Outlined.VolumeUp,
                if (muted) "Unmute" else "Mute",
                selected = muted,
                selectedColor = Color(0xFFFFB454)
            ) { muted = !muted }
            ShortActionButton(if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder, "Like", liked, Color(0xFFFF315D)) {
                liked = !liked
                if (liked) disliked = false
                onLike()
            }
            ShortActionButton(Icons.Outlined.ThumbDown, "Dislike", disliked, Color(0xFFFFB454)) {
                disliked = !disliked
                if (disliked) liked = false
                onDislike()
            }
            ShortActionButton(Icons.Outlined.BookmarkBorder, "Save", saved, Color(0xFFFFB454)) {
                saved = !saved
                onSave()
            }
            ShortActionButton(Icons.Outlined.Block, "Not interested", onClick = onNotInterested)
            ShortActionButton(Icons.Outlined.Download, "Download this short", onClick = onDownload)
            ShortActionButton(Icons.Outlined.OpenInNew, "Open player", onClick = onOpen)
        }
    }
}

@Composable
private fun ShortActionButton(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    description: String,
    selected: Boolean = false,
    selectedColor: Color = Color.White,
    onClick: () -> Unit
) {
    val tint by animateColorAsState(
        targetValue = if (selected) selectedColor else Color.White,
        label = "short-action-tint"
    )
    val scale by animateFloatAsState(
        targetValue = if (selected) 1.16f else 1f,
        label = "short-action-scale"
    )
    IconButton(onClick = onClick, modifier = Modifier.size(56.dp)) {
        Icon(
            imageVector = icon,
            contentDescription = description,
            tint = tint,
            modifier = Modifier.size(32.dp).graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
        )
    }
}

@Composable
private fun ShortInlinePlayer(video: ShortFeedVideo, modifier: Modifier, isActive: Boolean, shouldPrepare: Boolean, muted: Boolean, onEnded: () -> Unit) {
    val context = LocalContext.current
    val pageUrl = video.url
    val thumbnail = video.thumbnail
    var stream by remember(pageUrl) { mutableStateOf("") }
    var videoTrack by remember(pageUrl) { mutableStateOf("") }
    var audioTrack by remember(pageUrl) { mutableStateOf("") }
    var streamHeaders by remember(pageUrl) { mutableStateOf<Map<String, String>>(emptyMap()) }
    var videoHeaders by remember(pageUrl) { mutableStateOf<Map<String, String>>(emptyMap()) }
    var audioHeaders by remember(pageUrl) { mutableStateOf<Map<String, String>>(emptyMap()) }
    var subtitleConfigurations by remember(pageUrl) {
        mutableStateOf(emptyList<MediaItem.SubtitleConfiguration>())
    }
    var failure by remember(pageUrl) { mutableStateOf("") }
    val resolverHeadersJson = remember(pageUrl) {
        JSONObject().apply {
            put("referer", pageUrl)
            put("user-agent", runCatching { WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
            CookieManager.getInstance().getCookie(pageUrl)?.takeIf { it.isNotBlank() }?.let {
                put("cookie", it)
            }
        }.toString()
    }
    LaunchedEffect(pageUrl, shouldPrepare) {
        if (!shouldPrepare || stream.isNotBlank() || videoTrack.isNotBlank()) return@LaunchedEffect
        try {
            val raw = PlaybackStreamResolver.resolve(context, pageUrl, resolverHeadersJson)
            val result = JSONObject(raw)
            if (result.optBoolean("ok")) {
                stream = result.optString("url")
                videoTrack = result.optString("video_url")
                audioTrack = result.optString("audio_url")
                streamHeaders = readSafePlaybackHeaders(result.optJSONObject("http_headers"))
                videoHeaders = readSafePlaybackHeaders(result.optJSONObject("video_headers"))
                audioHeaders = readSafePlaybackHeaders(result.optJSONObject("audio_headers"))
                val subtitleArray = result.optJSONArray("subtitles")
                subtitleConfigurations = buildList {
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
                            add(MediaItem.SubtitleConfiguration.Builder(android.net.Uri.parse(trackUrl))
                                .setMimeType(mime).setLanguage(language)
                                .setLabel(track.optString("name").ifBlank { language }).build())
                        }
                    }
                }
            } else { failure = result.optString("error", "This source did not provide a playable video stream.") }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (t: Exception) {
            android.util.Log.e("MobsterShorts", "Short playback resolution failed for $pageUrl", t)
            failure = t.message ?: "Playback unavailable"
            // Do not turn an extraction failure into a full webpage inside the player.
        }
    }
    if (!shouldPrepare || (stream.isBlank() && (videoTrack.isBlank() || audioTrack.isBlank()))) {
        Box(modifier, contentAlignment = Alignment.Center) {
            if (thumbnail.isNotBlank()) {
                AsyncImage(model = thumbnail, contentDescription = null,
                    modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            }
            if (isActive && failure.isBlank()) ShortsVideoLoader()
            else if (isActive) Text(failure, Modifier.padding(MobsterSpacing.xl), color = Color.White)
        }
    } else {
        var playerFailure by remember(pageUrl) { mutableStateOf("") }
        val player = remember(stream, videoTrack, audioTrack) {
            runCatching {
                // Shorts keep a deliberately smaller buffer: the pager only prepares
                // the current and next page, so large per-player buffers waste mobile data.
                val loadControl = DefaultLoadControl.Builder()
                    .setBufferDurationsMs(3_000, 12_000, 500, 1_000)
                    .setTargetBufferBytes(8 * 1024 * 1024)
                    .setPrioritizeTimeOverSizeThresholds(true)
                    .build()
                val renderersFactory = DefaultRenderersFactory(context)
                    .setEnableDecoderFallback(true)
                    .setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_PREFER)
                ExoPlayer.Builder(context, renderersFactory)
                    .setLoadControl(loadControl)
                    .setAudioAttributes(
                        AudioAttributes.Builder()
                            .setUsage(androidx.media3.common.C.USAGE_MEDIA)
                            .setContentType(androidx.media3.common.C.AUDIO_CONTENT_TYPE_MOVIE)
                            .build(),
                        true
                    )
                    .setHandleAudioBecomingNoisy(true)
                    .build()
            }
                .onFailure { android.util.Log.e("MobsterShorts", "Could not create Shorts player", it) }
                .getOrNull()
        }
        if (player == null) {
            Box(modifier, contentAlignment = Alignment.Center) {
                Text("This video player could not be started. Try another video.", Modifier.padding(24.dp), color = Color.White)
            }
            return
        }
        var buffering by remember(pageUrl) { mutableStateOf(true) }
        var firstFrameRendered by remember(pageUrl) { mutableStateOf(false) }
        var historyRecorded by remember(pageUrl) { mutableStateOf(false) }
        var prepareStartedAt by remember(pageUrl) { mutableStateOf(0L) }
        LaunchedEffect(player) {
            var lastRecordedSecond = 0L
            while (true) {
                if (player.isPlaying) {
                    val second = player.currentPosition / 1000L
                    if (second >= lastRecordedSecond + 5L) {
                        FeedEngagement.record(context, "watch_duration", pageUrl, video.title,
                            video.uploader, video.platform, value = second,
                            duration = video.duration.toLong(), surface = "shorts")
                        lastRecordedSecond = second
                    }
                }
                delay(1000)
            }
        }
        DisposableEffect(player, stream, videoTrack, audioTrack, streamHeaders, videoHeaders, audioHeaders, subtitleConfigurations) {
            var bufferingStartedAt = 0L
            var bufferingEvents = 0
            var totalBufferingMs = 0L
            val listener = object : Player.Listener {
                override fun onPlaybackStateChanged(playbackState: Int) {
                    buffering = playbackState == Player.STATE_BUFFERING
                    if (playbackState == Player.STATE_BUFFERING && bufferingStartedAt == 0L) {
                        bufferingStartedAt = SystemClock.elapsedRealtime()
                    } else if (playbackState == Player.STATE_READY && bufferingStartedAt > 0L) {
                        val elapsed = SystemClock.elapsedRealtime() - bufferingStartedAt
                        totalBufferingMs += elapsed
                        bufferingEvents += 1
                        android.util.Log.d(
                            "MobsterPlaybackMetrics",
                            "surface=shorts rebuffer_ms=$elapsed events=$bufferingEvents total_ms=$totalBufferingMs"
                        )
                        bufferingStartedAt = 0L
                    }
                    if (playbackState == Player.STATE_READY && !historyRecorded) {
                        historyRecorded = true
                        WatchHistoryStore.record(context, WatchHistoryEntry(
                            pageUrl, video.title, thumbnail, video.uploader, video.platform
                        ))
                        FeedEngagement.record(context, "watch_start", pageUrl, video.title,
                            video.uploader, video.platform, duration = video.duration.toLong(),
                            surface = "shorts", thumbnail = thumbnail)
                    }
                    if (playbackState == Player.STATE_ENDED) onEnded()
                }
                override fun onRenderedFirstFrame() {
                    firstFrameRendered = true
                    buffering = false
                    if (prepareStartedAt > 0L) {
                        android.util.Log.i(
                            "MobsterPlaybackMetrics",
                            "surface=shorts first_frame_ms=${SystemClock.elapsedRealtime() - prepareStartedAt}"
                        )
                        prepareStartedAt = 0L
                    }
                }
                override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                    android.util.Log.e("MobsterShorts", "Shorts playback failed: $pageUrl", error)
                    buffering = false
                    playerFailure = error.message ?: "This video format is not supported."
                    // Keep the failure in the native player; never load the source page here.
                }
            }
            player.addListener(listener)
            try {
                if (videoTrack.isNotBlank() && audioTrack.isNotBlank()) {
                    val videoFactory = MediaPlaybackCache.mediaSourceFactory(context, videoHeaders)
                    val audioFactory = MediaPlaybackCache.mediaSourceFactory(context, audioHeaders)
                    player.setMediaSource(MergingMediaSource(
                        true,
                        videoFactory.createMediaSource(MediaItem.Builder().setUri(videoTrack)
                            .setSubtitleConfigurations(subtitleConfigurations).build()),
                        audioFactory.createMediaSource(MediaItem.fromUri(audioTrack))
                    ))
                } else {
                    val factory = MediaPlaybackCache.mediaSourceFactory(context, streamHeaders)
                    val mediaItem = MediaItem.Builder().setUri(stream)
                        .setSubtitleConfigurations(subtitleConfigurations).build()
                    player.setMediaSource(factory.createMediaSource(mediaItem))
                }
                if (subtitleConfigurations.isNotEmpty()) {
                    val textSelection = player.trackSelectionParameters.buildUpon()
                        .setTrackTypeDisabled(androidx.media3.common.C.TRACK_TYPE_TEXT, false)
                    subtitleConfigurations.first().language?.takeIf { it.isNotBlank() }?.let {
                        textSelection.setPreferredTextLanguage(it)
                    }
                    player.trackSelectionParameters = textSelection.build()
                }
                player.playWhenReady = false
                prepareStartedAt = SystemClock.elapsedRealtime()
                player.prepare()
            } catch (error: Exception) {
                android.util.Log.e("MobsterShorts", "Could not prepare Shorts media source: $pageUrl", error)
                buffering = false
                playerFailure = error.message ?: "This video could not be prepared."
                // Keep the failure in the native player; never load the source page here.
            }
            onDispose {
                player.playWhenReady = false
                player.pause()
                player.removeListener(listener)
                player.release()
            }
        }
        LaunchedEffect(player, muted) {
            player.volume = if (muted) 0f else 1f
        }
        LaunchedEffect(player, isActive) {
            if (isActive) {
                player.playWhenReady = true
                player.play()
            } else {
                player.playWhenReady = false
                player.pause()
            }
        }
        if (playerFailure.isNotBlank()) {
            Box(modifier, contentAlignment = Alignment.Center) {
                Text(playerFailure, Modifier.padding(24.dp), color = Color.White)
            }
        } else {
            Box(modifier) {
                AndroidView(modifier = Modifier.fillMaxSize(), factory = { ctx ->
                    SwipeThroughPlayerView(ctx).apply {
                        this.player = player
                        useController = false
                        resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_ZOOM
                        setShutterBackgroundColor(android.graphics.Color.TRANSPARENT)
                    }
                }, update = { it.player = player })
                if (isActive && (!firstFrameRendered || buffering)) {
                    Box(Modifier.align(Alignment.Center)) { ShortsVideoLoader() }
                }
            }
        }
    }
}


private class SwipeThroughPlayerView(context: Context) : PlayerView(context) {
    init {
        // This is a video surface, not a touch controller. Let Compose's
        // VerticalPager own vertical gestures instead of allowing PlayerView
        // to claim the gesture stream after a few page transitions.
        useController = false
        isClickable = false
        isFocusable = false
        isFocusableInTouchMode = false
    }

    override fun onTouchEvent(event: MotionEvent): Boolean = false
}

@Composable
private fun ShortsVideoLoader() {
    Surface(
        shape = RoundedCornerShape(MobsterCorners.card),
        color = Color.Black.copy(alpha = .62f)
    ) {
        Box(Modifier.size(58.dp), contentAlignment = Alignment.Center) {
            CircularProgressIndicator(
                modifier = Modifier.size(27.dp),
                color = Color.White,
                strokeWidth = 2.5.dp
            )
        }
    }
}
