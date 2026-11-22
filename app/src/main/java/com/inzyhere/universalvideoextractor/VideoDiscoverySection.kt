package com.inzyhere.universalvideoextractor

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import java.net.HttpURLConnection
import java.net.URL
import android.webkit.CookieManager
import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.filled.Favorite
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Public
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material.ExperimentalMaterialApi
import androidx.compose.material.pullrefresh.pullRefresh
import androidx.compose.material.pullrefresh.rememberPullRefreshState
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.debounce
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs
import org.json.JSONObject

private data class FeedVideo(
    val id: String,
    val title: String,
    val url: String,
    val thumbnail: String,
    val uploader: String,
    val duration: Int,
    val platform: String,
    val viewCount: Long = 0L,
    val likeCount: Long = 0L,
    val creatorFollowers: Long = 0L,
    val channelId: String = "",
    val channelUrl: String = "",
    val creatorAvatar: String = ""
)

private data class FeedPlaylist(
    val id: String,
    val title: String,
    val url: String,
    val thumbnail: String,
    val uploader: String,
    val videoCount: Int,
    val platform: String
)

private fun isGenericHomeDiscoveryQuery(value: String): Boolean {
    val query = value.trim().lowercase()
    return query in setOf("popular videos", "trending videos", "for you") ||
        query.startsWith("trending videos in ") ||
        query.startsWith("popular entertainment videos in ")
}

private fun isTransientHomeDiscoveryFailure(error: Throwable): Boolean {
    var current: Throwable? = error
    repeat(12) {
        val cause = current ?: return false
        if (cause is java.net.UnknownHostException ||
            cause is java.net.SocketTimeoutException ||
            cause is java.net.ConnectException ||
            cause is java.net.NoRouteToHostException ||
            cause is java.io.EOFException ||
            cause is java.io.InterruptedIOException
        ) return true
        val message = cause.message.orEmpty().lowercase()
        if (listOf("timed out", "timeout", "connection reset", "connection refused",
                "temporary failure", "network is unreachable", "http 429", "http 502",
                "http 503", "http 504").any { message.contains(it) }) return true
        current = cause.cause
    }
    return false
}

@OptIn(ExperimentalMaterialApi::class, FlowPreview::class)
@Composable
fun VideoDiscoverySection(
    modifier: Modifier = Modifier,
    homeReselectKey: Int = 0,
    onSearch: () -> Unit = {},
    onOpenDownloads: () -> Unit = {},
    onOpenSettings: () -> Unit = {},
    onOpenHistory: () -> Unit = {},
    onOpenShorts: () -> Unit = {}
) {
    val context = LocalContext.current
    val accountToken by YouTubeAccountSession.accessToken.collectAsState()
    val playbackTuning by MobsterInstantPlaybackEngine.observeTuning(context).collectAsState()
    val scope = rememberCoroutineScope()
    // Search input stays empty; discovery runs independently.
    var query by remember { mutableStateOf("") }
    var feedQuery by remember { mutableStateOf("popular videos") }
    var videos by remember { mutableStateOf(emptyList<FeedVideo>()) }
    var playlists by remember { mutableStateOf(emptyList<FeedPlaylist>()) }
    var loading by remember { mutableStateOf(true) }
    // A newer refresh/search invalidates older in-flight results so slow providers
    // cannot overwrite the feed the user most recently requested.
    var requestGeneration by remember { mutableIntStateOf(0) }
    var page by remember { mutableIntStateOf(0) }
    var hasMore by remember { mutableStateOf(true) }
    var consecutiveEmptyPages by remember { mutableIntStateOf(0) }
    val listState = rememberLazyListState()
    var message by remember { mutableStateOf("Loading your feed…") }
    var refreshing by remember { mutableStateOf(false) }
    var refreshMode by remember { mutableStateOf(false) }
    var downloadTarget by remember { mutableStateOf<FeedVideo?>(null) }
    var activePlayer by remember { mutableStateOf<FeedVideo?>(null) }
    var fullscreenPlayerUrl by remember { mutableStateOf("") }
    val hostActivity = remember(context) { findMobsterActivity(context) }
    val originalRequestedOrientation = remember(hostActivity) {
        hostActivity?.requestedOrientation ?: android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
    }
    val originalSystemUiVisibility = remember(hostActivity) {
        hostActivity?.window?.decorView?.systemUiVisibility
            ?: android.view.View.SYSTEM_UI_FLAG_VISIBLE
    }
    androidx.compose.runtime.DisposableEffect(fullscreenPlayerUrl, hostActivity) {
        val window = hostActivity?.window
        val decor = window?.decorView
        if (fullscreenPlayerUrl.isNotBlank()) {
            hostActivity?.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
            decor?.systemUiVisibility = (
                android.view.View.SYSTEM_UI_FLAG_FULLSCREEN or
                    android.view.View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                    android.view.View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
                    android.view.View.SYSTEM_UI_FLAG_LAYOUT_STABLE or
                    android.view.View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                    android.view.View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                )
        } else {
            hostActivity?.requestedOrientation = originalRequestedOrientation
            decor?.systemUiVisibility = originalSystemUiVisibility
        }
        onDispose {
            hostActivity?.requestedOrientation = originalRequestedOrientation
            decor?.systemUiVisibility = originalSystemUiVisibility
        }
    }
    var retryScheduled by remember { mutableStateOf(false) }
    var manuallyClosedVideo by remember { mutableStateOf("") }

    val searchLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == android.app.Activity.RESULT_OK) {
            val payload = result.data?.getStringExtra(DiscoverySearchActivity.EXTRA_RESULTS_JSON).orEmpty()
            val term = result.data?.getStringExtra(DiscoverySearchActivity.EXTRA_RESULT_QUERY).orEmpty()
            val array = runCatching { org.json.JSONArray(payload) }.getOrNull()
            val returned = buildList {
                if (array != null) for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val url = item.optString("url")
                    if (url.startsWith("https://") || url.startsWith("http://")) {
                        add(FeedVideo(item.optString("id", url), item.optString("title", "Video"),
                            url, item.optString("thumbnail"), item.optString("uploader"),
                            item.optInt("duration"), item.optString("platform", "Video"),
                            item.optLong("view_count"), item.optLong("like_count"),
                            item.optLong("channel_follower_count"), item.optString("channel_id"),
                            item.optString("channel_url"), item.optString("creator_avatar")))
                    }
                }
            }.distinctBy { it.url }
            if (returned.isNotEmpty()) {
                fullscreenPlayerUrl = ""
                retryScheduled = false
                refreshing = false
                refreshMode = false
                requestGeneration += 1
                loading = false
                videos = returned
                playlists = emptyList()
                page = 0
                hasMore = false
                feedQuery = term.ifBlank { "popular videos" }
                query = feedQuery
                message = "Search results · ${returned.size} videos"
                activePlayer = null
                manuallyClosedVideo = ""
                val saved = org.json.JSONArray().apply {
                    returned.forEach { item ->
                        put(JSONObject().put("id", item.id).put("title", item.title)
                            .put("url", item.url).put("thumbnail", item.thumbnail)
                            .put("uploader", item.uploader).put("duration", item.duration)
                                                .put("platform", item.platform).put("view_count", item.viewCount)
                            .put("like_count", item.likeCount).put("channel_follower_count", item.creatorFollowers)
                            .put("channel_id", item.channelId).put("channel_url", item.channelUrl)
                            .put("creator_avatar", item.creatorAvatar))
                    }
                }
                context.getSharedPreferences("mobster_discovery", 0).edit()
                    .putString("last_query", feedQuery).putInt("last_page", 0)
                    .putString("feed_items", saved.toString()).apply()
                scope.launch { listState.scrollToItem(0) }
            }
        }
    }

    suspend fun load(
        search: String,
        requestedPage: Int = 0,
        append: Boolean = false,
        force: Boolean = false
    ) {
        if (loading && append && !force) return
        // Claim the loading slot before cache I/O so simultaneous scroll signals
        // cannot start duplicate requests for the same page.
        loading = true
        val requestId = if (append) requestGeneration else ++requestGeneration
        if (!append) {
            retryScheduled = false
            refreshMode = false
            refreshing = false
            // A refresh or new query starts a new feed generation. Clear stale
            // MediaSources before the new page indices are registered.
            context.startService(
                Intent(context, MobsterPlaybackService::class.java)
                    .setAction(MobsterPlaybackService.ACTION_RESET_HOME_PRELOADS)
            )
            consecutiveEmptyPages = 0
            playlists = emptyList()
        }
        var retryPage: Int? = null
        val prefs = context.getSharedPreferences("mobster_discovery", 0)
        val cacheKey = "feed_cache_" + (search.trim().lowercase() + ":" + requestedPage).hashCode()
        // Render the last successful page immediately, then revalidate it from the network.
        // A short TTL avoids treating cached discovery results as permanently fresh.
        run {
            val cached = withContext(Dispatchers.IO) { prefs.getString(cacheKey, null) }
            if (requestId != requestGeneration) return
            if (!cached.isNullOrBlank()) {
                runCatching {
                    val cachedJson = JSONObject(cached)
                    if (cachedJson.optBoolean("ok")) {
                        val cachedArray = cachedJson.optJSONArray("videos")
                        val cachedVideos = buildList {
                            if (cachedArray != null) for (i in 0 until cachedArray.length()) {
                                val item = cachedArray.optJSONObject(i) ?: continue
                                val url = item.optString("url")
                                if (url.startsWith("https://") || url.startsWith("http://")) add(
                                    FeedVideo(item.optString("id", url), item.optString("title", "Video"),
                                        url, item.optString("thumbnail"), item.optString("uploader"),
                                        item.optInt("duration"), item.optString("platform", "Video"),
                                        item.optLong("view_count"), item.optLong("like_count"),
                                        item.optLong("channel_follower_count"), item.optString("channel_id"),
                                item.optString("channel_url"), item.optString("creator_avatar"))
                                )
                            }
                        }
                        val cachedPlaylistArray = cachedJson.optJSONArray("playlists")
                        val cachedPlaylists = buildList {
                            if (cachedPlaylistArray != null) for (i in 0 until cachedPlaylistArray.length()) {
                                val item = cachedPlaylistArray.optJSONObject(i) ?: continue
                                val url = item.optString("url")
                                if (url.startsWith("https://") || url.startsWith("http://")) add(
                                    FeedPlaylist(item.optString("id", url), item.optString("title", "Playlist"),
                                        url, item.optString("thumbnail"), item.optString("uploader"),
                                        item.optInt("playlist_count"), item.optString("platform", "YouTube"))
                                )
                            }
                        }
                        if (cachedPlaylists.isNotEmpty()) playlists = cachedPlaylists
                        if (cachedVideos.isNotEmpty() || cachedPlaylists.isNotEmpty()) {
                            videos = (if (append) {
                                if (refreshMode) cachedVideos + videos else videos + cachedVideos
                            } else cachedVideos).distinctBy { it.url }
                            // Cached entries improve perceived speed but are not proof
                            // that the network refresh found new content.
                            page = requestedPage
                            hasMore = cachedJson.optBoolean("has_more", true)
                            message = "Showing saved discovery · updating feed…"
                        }
                    }
                }.onFailure { android.util.Log.w("MobsterFeed", "Ignoring invalid feed cache", it) }
            }
        }
        if (requestId != requestGeneration) return
        message = if (videos.isEmpty()) "Finding videos across platforms…" else "Updating your feed…"
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                scope.launch(Dispatchers.IO) {
                    runCatching { MobsterApi.refreshFollowingRecommendations(context) }
                        .onFailure { android.util.Log.w("MobsterFeed", "Following-based recommendations unavailable; using local ranking", it) }
                }
                if (FeedEngagement.hasPendingCloudRevocation(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.retryCloudLearningRevocation(context) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Pending cloud revocation retry failed", it) }
                    }
                } else if (FeedEngagement.shouldRefreshCloudSyncConsent(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.refreshCloudLearningConsent(context) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Optional consent refresh unavailable; continuing locally", it) }
                    }
                } else if (FeedEngagement.cloudLearningSyncEnabled(context) &&
                    FeedEngagement.shouldAttemptCloudModelSync(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.syncRecommendationModel(context) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Optional recommendation sync unavailable; continuing locally", it) }
                    }
                }
                val profile = FeedEngagement.profile(context)
                FeedEngagement.addSeenCandidates(profile, videos.map { it.url })
                Python.getInstance().getModule("feed_bridge")
                    .callAttr("search_videos", search, 24, requestedPage, profile.toString(), "home").toString()
            }
            if (requestId != requestGeneration) return
            val json = JSONObject(raw)
            json.optJSONObject("adaptive_ranker")?.let { model ->
                FeedEngagement.saveAdaptiveRankerModel(context, model)
                if (FeedEngagement.cloudLearningSyncEnabled(context)) {
                    scope.launch(Dispatchers.IO) {
                        runCatching { MobsterApi.publishRecommendationModelIfPromoted(context, model) }
                            .onFailure { android.util.Log.w("MobsterFeed", "Optional recommendation upload failed", it) }
                    }
                }
            }
            page = requestedPage
            if (!json.optBoolean("ok")) {
                val canRotateDiscovery = isGenericHomeDiscoveryQuery(search)
                if (canRotateDiscovery) {
                    consecutiveEmptyPages = (consecutiveEmptyPages + 1).coerceAtMost(10)
                    hasMore = true
                    if (refreshMode && consecutiveEmptyPages >= 3) {
                        refreshing = false
                        refreshMode = false
                        message = "No new videos yet. Keep scrolling or pull to try again."
                    } else {
                        retryPage = requestedPage + 1
                        message = if (videos.isEmpty()) "Searching more video sources…" else "Finding more videos…"
                    }
                } else {
                    hasMore = false
                    if (refreshMode) {
                        refreshing = false
                        refreshMode = false
                    }
                    if (videos.isEmpty()) message = json.optString("error", "Couldn't load the feed.")
                }
            } else {
                val array = json.optJSONArray("videos")
                val found = buildList {
                    if (array != null) for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        if (!url.startsWith("https://") && !url.startsWith("http://")) continue
                        add(FeedVideo(
                            item.optString("id", url),
                            item.optString("title", "Video"),
                            url,
                            item.optString("thumbnail"),
                            item.optString("uploader"),
                            item.optInt("duration"),
                            item.optString("platform", "Video"),
                            item.optLong("view_count"),
                            item.optLong("like_count"),
                            item.optLong("channel_follower_count"),
                            item.optString("channel_id"), item.optString("channel_url"),
                            item.optString("creator_avatar")
                        ))
                    }
                }
                // Render provider results immediately. Account statistics are useful
                // decoration, not a prerequisite for showing or starting the video.
                val enrichedFound = found
                val playlistArray = json.optJSONArray("playlists")
                val foundPlaylists = buildList {
                    if (playlistArray != null) for (i in 0 until playlistArray.length()) {
                        val item = playlistArray.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        if (url.startsWith("https://") || url.startsWith("http://")) add(
                            FeedPlaylist(item.optString("id", url), item.optString("title", "Playlist"),
                                url, item.optString("thumbnail"), item.optString("uploader"),
                                item.optInt("playlist_count"), item.optString("platform", "YouTube"))
                        )
                    }
                }
                if (!append) playlists = foundPlaylists
                val merged = if (append) {
                    (if (refreshMode) enrichedFound + videos else videos + enrichedFound).distinctBy { it.url }
                } else enrichedFound.distinctBy { it.url }
                val addedCount = if (append) merged.size - videos.size else merged.size
                val canRotateDiscovery = isGenericHomeDiscoveryQuery(search)
                if (addedCount <= 0 && canRotateDiscovery) {
                    // Generic Home discovery keeps rotating regional/topic lanes when
                    // a provider repeats results. Do not falsely end the feed after 3 pages.
                    consecutiveEmptyPages = (consecutiveEmptyPages + 1).coerceAtMost(10)
                    hasMore = true
                    if (refreshMode && consecutiveEmptyPages >= 3) {
                        refreshing = false
                        refreshMode = false
                        message = "No new videos yet. Keep scrolling or pull to try again."
                    } else {
                        retryPage = requestedPage + 1
                        message = if (videos.isEmpty()) "Searching more video sources…" else "Finding more videos…"
                    }
                } else {
                    if (addedCount > 0) consecutiveEmptyPages = 0
                    hasMore = json.optBoolean("has_more", false) || canRotateDiscovery
                    videos = merged
                    val enrichmentToken = accountToken
                    val youtubeItems = found.filter { it.platform.contains("youtube", true) }
                    if (enrichmentToken != null && youtubeItems.isNotEmpty()) {
                        scope.launch {
                            val urls = youtubeItems.map { it.url }
                            val channelIds = youtubeItems.map { it.channelId }
                            val counts = runCatching {
                                YouTubeAccountClient.loadLikeCounts(enrichmentToken, urls)
                            }.onFailure {
                                android.util.Log.w("MobsterFeed", "Unable to refresh YouTube like counts", it)
                            }.getOrDefault(emptyMap())
                            val subscriberCounts = runCatching {
                                YouTubeAccountClient.loadSubscriberCounts(enrichmentToken, channelIds)
                            }.onFailure {
                                android.util.Log.w("MobsterFeed", "Unable to refresh YouTube subscriber counts", it)
                            }.getOrDefault(emptyMap())
                            if (requestId == requestGeneration && accountToken == enrichmentToken) {
                                val enrichedByUrl = youtubeItems.associate { item ->
                                    val id = YouTubeAccountClient.videoIdFromUrl(item.url)
                                    item.url to item.copy(
                                        likeCount = counts[id] ?: item.likeCount,
                                        creatorFollowers = subscriberCounts[item.channelId] ?: item.creatorFollowers
                                    )
                                }
                                videos = videos.map { current -> enrichedByUrl[current.url] ?: current }
                            }
                        }
                    }
                    if (refreshMode && addedCount > 0) {
                        refreshing = false
                        refreshMode = false
                    }
                    page = requestedPage
                    val durableItems = org.json.JSONArray().apply {
                        merged.takeLast(400).forEach { item ->
                            put(JSONObject().put("id", item.id).put("title", item.title)
                                .put("url", item.url).put("thumbnail", item.thumbnail)
                                .put("uploader", item.uploader).put("duration", item.duration)
                                                            .put("platform", item.platform).put("view_count", item.viewCount)
                                .put("like_count", item.likeCount).put("channel_follower_count", item.creatorFollowers)
                                .put("channel_id", item.channelId).put("channel_url", item.channelUrl)
                                .put("creator_avatar", item.creatorAvatar))
                        }
                    }
                    prefs.edit().putString("last_query", search).putInt("last_page", requestedPage)
                        .putString("feed_items", durableItems.toString())
                        .putString(cacheKey, raw).putLong(cacheKey + "_at", System.currentTimeMillis()).apply()
                    val sourceCounts = json.optJSONObject("source_counts")
                    val sourceSummary = buildList {
                        if (sourceCounts != null) {
                            val keys = sourceCounts.keys()
                            while (keys.hasNext()) {
                                val platformName = keys.next()
                                val count = sourceCounts.optInt(platformName)
                                if (count > 0) add("$platformName $count")
                            }
                        }
                    }
                    val providerErrors = json.optJSONArray("provider_errors")
                    val failedSourceCount = providerErrors?.length() ?: 0
                    message = if (videos.isEmpty()) {
                        "No matching videos found. Pull to retry."
                    } else {
                        buildString {
                            append("${videos.size} videos")
                            if (sourceSummary.isNotEmpty()) {
                                append(" · ").append(sourceSummary.joinToString(" · "))
                            }
                            if (failedSourceCount > 0) {
                                append(" · ").append(failedSourceCount)
                                append(if (failedSourceCount == 1) " source temporarily unavailable" else " sources temporarily unavailable")
                            }
                        }
                    }
                }
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (requestId == requestGeneration) {
                if (isGenericHomeDiscoveryQuery(search) && isTransientHomeDiscoveryFailure(error)) {
                    consecutiveEmptyPages = (consecutiveEmptyPages + 1).coerceAtMost(10)
                    if (videos.isNotEmpty() || consecutiveEmptyPages < 3) {
                        retryPage = requestedPage
                        hasMore = true
                        message = if (videos.isEmpty()) "Connection interrupted · retrying discovery…" else "Connection interrupted · finding more videos…"
                    } else {
                        hasMore = false
                        if (refreshMode) {
                            refreshing = false
                            refreshMode = false
                        }
                        message = "Couldn't connect to video sources. Pull to try again."
                    }
                } else {
                    message = if (videos.isEmpty()) {
                        "Discovery failed (${error.javaClass.simpleName}): ${error.message ?: "No additional details"}"
                    } else {
                        "Couldn't load more videos (${error.javaClass.simpleName}): ${error.message ?: "Unknown error"}"
                    }
                }
            }
            android.util.Log.e("MobsterFeed", "Feed load failed", error)
        } finally {
            if (requestId == requestGeneration) {
                loading = false
                if (retryPage != null) {
                    val nextPage = retryPage
                    retryScheduled = true
                    val backoffMs = (350L * (1L shl consecutiveEmptyPages.coerceIn(0, 6)))
                        .coerceAtMost(30_000L)
                    scope.launch {
                        delay(backoffMs)
                        if (requestId == requestGeneration) {
                            retryScheduled = false
                            if (!loading) load(search, nextPage, true)
                        }
                    }
                } else if (refreshMode) {
                    refreshing = false
                    refreshMode = false
                }
            }
        }
    }

    val locationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        context.getSharedPreferences("mobster_discovery", 0).edit()
            .putBoolean("location_permission_granted", granted).apply()
        if (granted) scope.launch {
            val region = regionalDiscoveryLabel(context)
            val regionalQuery = "trending videos in " + region
            val entertainmentQuery = "popular entertainment videos in " + region
            query = regionalQuery
            feedQuery = regionalQuery
            page = 0
            hasMore = true
            load(regionalQuery, 0, false)
            // load() owns a single in-flight slot. Run the second cold-start
            // lane only after the regional request releases that slot.
            load(entertainmentQuery, 0, true)
        }
    }

    LaunchedEffect(Unit) {
        val prefs = context.getSharedPreferences("mobster_discovery", 0)
        val restored = withContext(Dispatchers.IO) {
            runCatching {
                val array = org.json.JSONArray(prefs.getString("feed_items", "[]"))
                buildList {
                    for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        if (url.startsWith("https://") || url.startsWith("http://")) add(
                            FeedVideo(item.optString("id", url), item.optString("title", "Video"),
                                url, item.optString("thumbnail"), item.optString("uploader"),
                                item.optInt("duration"), item.optString("platform", "Video"),
                                item.optLong("view_count"), item.optLong("like_count"),
                                item.optLong("channel_follower_count"),
                            item.optString("channel_id"), item.optString("channel_url"),
                            item.optString("creator_avatar")
                        ))
                    }
                }
            }.getOrElse { emptyList() }
        }
        val savedQuery = prefs.getString("last_query", "popular videos") ?: "popular videos"
        val savedPage = prefs.getInt("last_page", -1)
        if (restored.isNotEmpty() && savedPage >= 0) {
            videos = restored.distinctBy { it.url }
            feedQuery = savedQuery
            page = savedPage
            message = "Restored your feed · finding new videos…"
        }
        loading = false

        val isFirstDiscovery = restored.isEmpty() &&
            !prefs.getBoolean("cold_start_recommendations_initialized", false)
        if (isFirstDiscovery) {
            prefs.edit().putBoolean("cold_start_recommendations_initialized", true).apply()
            val hasCoarseLocation = androidx.core.content.ContextCompat.checkSelfPermission(
                context, android.Manifest.permission.ACCESS_COARSE_LOCATION
            ) == android.content.pm.PackageManager.PERMISSION_GRANTED
            if (!hasCoarseLocation && !prefs.getBoolean("location_permission_prompted", false)) {
                prefs.edit().putBoolean("location_permission_prompted", true).apply()
                // Approximate location only. Country-level discovery still works
                // when the user declines or Android has no recent location fix.
                locationPermissionLauncher.launch(android.Manifest.permission.ACCESS_COARSE_LOCATION)
            }
            val region = regionalDiscoveryLabel(context)
            val regionalQuery = "trending videos in " + region
            val entertainmentQuery = "popular entertainment videos in " + region
            query = regionalQuery
            feedQuery = regionalQuery
            page = 0
            hasMore = true
            load(regionalQuery, 0, false)
            // load() owns a single in-flight slot. Run the second cold-start
            // lane only after the regional request releases that slot.
            load(entertainmentQuery, 0, true)
            return@LaunchedEffect
        }

        val nextDiscoveryPage = if (restored.isNotEmpty() && savedPage >= 0) {
            maxOf(prefs.getInt("home_refresh_seed", 0), savedPage) + 1
        } else {
            0
        }
        prefs.edit().putInt("home_refresh_seed", nextDiscoveryPage).apply()
        // Keep the last feed visible while requesting a genuinely new discovery
        // lane on every fresh Home entry, rather than replaying the same cached page.
        page = nextDiscoveryPage
        load(savedQuery, nextDiscoveryPage, false)
    }

    // Resolve the visible item and upcoming items concurrently. The shared
    // resolver cache lets the eventual player reuse the exact fresh result.
    LaunchedEffect(videos, activePlayer, playbackTuning.preloadDepth) {
        val activeIndex = activePlayer?.let { active -> videos.indexOfFirst { it.url == active.url } } ?: -1
        val firstIndex = if (activeIndex >= 0) activeIndex + 1 else 0
        val candidates = (firstIndex until minOf(videos.size, firstIndex + playbackTuning.preloadDepth))
            .mapNotNull { index -> videos.getOrNull(index)?.let { index to it } }
        kotlinx.coroutines.coroutineScope {
            candidates.map { (candidateIndex, candidate) ->
                async {
                    try {
                        val headers = JSONObject().apply {
                            put("referer", candidate.url)
                            put("user-agent", runCatching {
                                android.webkit.WebSettings.getDefaultUserAgent(context)
                            }.getOrDefault(""))
                            CookieManager.getInstance().getCookie(candidate.url)?.takeIf { it.isNotBlank() }?.let {
                                put("cookie", it)
                            }
                        }.toString()
                        val payload = PlaybackStreamResolver.resolve(context, candidate.url, headers)
                        context.startService(
                            Intent(context, MobsterPlaybackService::class.java).apply {
                                action = MobsterPlaybackService.ACTION_PRELOAD_RESOLVED
                                putExtra(MobsterPlaybackService.EXTRA_PRELOAD_URL, candidate.url)
                                putExtra(MobsterPlaybackService.EXTRA_PRELOAD_TITLE, candidate.title)
                                putExtra(MobsterPlaybackService.EXTRA_PRELOAD_PAYLOAD, payload)
                                putExtra(MobsterPlaybackService.EXTRA_PRELOAD_INDEX, candidateIndex)
                                putExtra(
                                    MobsterPlaybackService.EXTRA_PRELOAD_CURRENT_INDEX,
                                    if (activeIndex >= 0) activeIndex else firstIndex
                                )
                            }
                        )
                    } catch (cancelled: kotlinx.coroutines.CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        android.util.Log.d("MobsterPreload", "Upcoming feed item resolution deferred", error)
                    }
                }
            }.forEach { it.await() }
        }
    }

    LaunchedEffect(homeReselectKey) {
        if (homeReselectKey > 0) listState.animateScrollToItem(0)
    }

    fun openWebSearch(term: String) {
        val value = term.trim()
        val target = when {
            value.startsWith("https://", true) || value.startsWith("http://", true) -> value
            value.contains(".") && !value.contains(" ") &&
                android.util.Patterns.WEB_URL.matcher(value).matches() -> "https://$value"
            else -> "https://www.google.com/search?q=" + Uri.encode(value)
        }
        context.startActivity(Intent(context, BrowserActivity::class.java).apply {
            putExtra(BrowserActivity.EXTRA_START_URL, target)
        })
    }

    fun submitFeedSearch(term: String) {
        val value = term.trim()
        if (value.isBlank()) return
        val candidateAddress = if (value.startsWith("http://", true) || value.startsWith("https://", true)) {
            value
        } else {
            "https://$value"
        }
        val parsed = runCatching { Uri.parse(candidateAddress) }.getOrNull()
        val host = parsed?.host.orEmpty().lowercase().removePrefix("www.")
        val validDomain = Regex("^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$")
            .matches(host)
        val isAddress = parsed != null &&
            (parsed.scheme.equals("https", true) || parsed.scheme.equals("http", true)) &&
            validDomain && !value.any { it.isWhitespace() }
        if (isAddress) {
            if (isDirectMediaPageUrl(candidateAddress)) {
                context.startActivity(Intent(context, SearchActivity::class.java).apply {
                    putExtra(SearchActivity.EXTRA_ANALYZE_URL, candidateAddress)
                })
            } else {
                context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                    putExtra(BrowserActivity.EXTRA_START_URL, candidateAddress)
                })
            }
        } else {
            searchLauncher.launch(Intent(context, DiscoverySearchActivity::class.java).apply {
                putExtra(DiscoverySearchActivity.EXTRA_QUERY, value)
            })
        }
    }

    // Select the Home card nearest the viewport centre. Only that card owns
    // the shared player, so scrolling replaces the current source.
    LaunchedEffect(listState, videos, fullscreenPlayerUrl) {
        if (fullscreenPlayerUrl.isNotBlank()) return@LaunchedEffect
        snapshotFlow {
            val layout = listState.layoutInfo
            val center = (layout.viewportStartOffset + layout.viewportEndOffset) / 2
            layout.visibleItemsInfo.mapNotNull { info ->
                val video = videos.getOrNull(info.index - 4) ?: return@mapNotNull null
                video to abs((info.offset + info.size / 2) - center)
            }.minByOrNull { it.second }?.first
        }.distinctUntilChanged().debounce(180).collect { candidate ->
            if (candidate == null) {
                if (activePlayer != null) {
                    context.startService(Intent(context, MobsterPlaybackService::class.java)
                        .setAction(MobsterPlaybackService.ACTION_STOP_PLAYBACK))
                    activePlayer = null
                }
            } else if (candidate.url != manuallyClosedVideo && activePlayer?.url != candidate.url) {
                manuallyClosedVideo = ""
                activePlayer = candidate
            }
        }
    }

    LaunchedEffect(listState, videos, feedQuery) {
        var previouslyVisible = emptySet<String>()
        snapshotFlow { listState.layoutInfo.visibleItemsInfo.mapNotNull { info ->
            videos.getOrNull(info.index - 4)?.let { video -> (info.index - 4) to video }
        } }.collect { visible ->
            val currentUrls = visible.map { it.second.url }.toSet()
            visible.forEach { (position, video) ->
                FeedEngagement.record(context, "impression", video.url, video.title,
                    video.uploader, video.platform, feedQuery,
                    duration = video.duration.toLong(), surface = "home", position = position)
            }
            (previouslyVisible - currentUrls).forEach { url ->
                videos.firstOrNull { it.url == url }?.let { departed ->
                    if (!FeedEngagement.wasWatched(context, departed.url)) {
                        FeedEngagement.record(context, "swipe_away", departed.url, departed.title,
                            departed.uploader, departed.platform, feedQuery,
                            duration = departed.duration.toLong(), surface = "home",
                            position = videos.indexOfFirst { it.url == departed.url })
                    }
                }
            }
            previouslyVisible = currentUrls
        }
    }

    LaunchedEffect(listState, videos.size, hasMore, feedQuery, loading, retryScheduled) {
        if (retryScheduled) return@LaunchedEffect
        snapshotFlow { listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0 }
            .distinctUntilChanged()
            .collect { lastVisible ->
                val total = listState.layoutInfo.totalItemsCount
                if (!loading && hasMore && total > 0 && lastVisible >= total - 6) {
                    load(feedQuery, page + 1, true)
                }
            }
    }

    val pullRefreshState = rememberPullRefreshState(
        refreshing = refreshing,
        onRefresh = {
            // A pull gesture must supersede an in-flight page request, not silently do nothing.
            scope.launch {
                refreshing = true
                refreshMode = true
                loading = true
                consecutiveEmptyPages = 0
                retryScheduled = false
                requestGeneration += 1
                hasMore = true
                feedQuery = feedQuery.ifBlank { query.ifBlank { "popular videos" } }
                // Rotate the generic discovery lane on every manual refresh.
                // Re-requesting page 0 replayed the same lane and its page cache.
                val prefs = context.getSharedPreferences("mobster_discovery", 0)
                val refreshPage = maxOf(
                    prefs.getInt("home_refresh_seed", 0),
                    prefs.getInt("last_page", 0) + 1
                ) + 1
                prefs.edit().putInt("home_refresh_seed", refreshPage).apply()
                page = refreshPage
                scope.launch { listState.animateScrollToItem(0) }
                try {
                    load(feedQuery, refreshPage, true, force = true)
                } finally {
                    if (!retryScheduled && refreshMode) {
                        refreshing = false
                        refreshMode = false
                    }
                }
            }
        }
    )
    Box(modifier.fillMaxSize().pullRefresh(pullRefreshState)) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        state = listState,
        contentPadding = androidx.compose.foundation.layout.PaddingValues(
            start = MobsterSpacing.md, top = MobsterSpacing.sm, end = MobsterSpacing.md, bottom = MobsterSpacing.xl
        ),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.md)
    ) {
        item {
            Row(
                Modifier.fillMaxWidth().padding(top = MobsterSpacing.sm, bottom = MobsterSpacing.xs),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text("MOBSTER", style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold,
                        letterSpacing = 1.4.sp)
                    Text("Discover", style = MaterialTheme.typography.headlineLarge,
                        color = MaterialTheme.colorScheme.onBackground)
                }
                IconButton(onClick = onOpenDownloads) {
                    Icon(Icons.Outlined.Download, contentDescription = "Downloads")
                }
                IconButton(onClick = onSearch) {
                    Icon(Icons.Outlined.Search, contentDescription = "Search")
                }
                IconButton(onClick = onOpenSettings) {
                    Icon(Icons.Outlined.Settings, contentDescription = "Settings")
                }
            }
        }
        item {
            val recent = remember { WatchHistoryStore.all(context).take(8) }
            Column(verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                if (recent.isNotEmpty()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Pick up where you left off", Modifier.weight(1f),
                            style = MaterialTheme.typography.titleMedium)
                        Text("History", Modifier.clickable(onClick = onOpenHistory),
                            color = MaterialTheme.colorScheme.primary,
                            style = MaterialTheme.typography.labelLarge)
                    }
                    Row(Modifier.horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        recent.forEach { entry ->
                            Column(Modifier.width(154.dp).clickable {
                                context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, entry.url)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, entry.title)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, entry.thumbnail)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, entry.uploader)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, entry.platform)
                                })
                            }, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                AsyncImage(model = entry.thumbnail.ifBlank { null }, contentDescription = entry.title,
                                    modifier = Modifier.fillMaxWidth().height(88.dp)
                                        .clip(RoundedCornerShape(MobsterCorners.control)),
                                    contentScale = ContentScale.Crop)
                                Text(entry.title, style = MaterialTheme.typography.labelLarge,
                                    maxLines = 2, overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                    listOf("History" to Icons.Outlined.History, "Downloads" to Icons.Outlined.Download,
                        "Shorts" to Icons.Outlined.PlayArrow).forEach { (label, icon) ->
                        Surface(
                            onClick = when (label) {
                                "History" -> onOpenHistory
                                "Downloads" -> onOpenDownloads
                                else -> onOpenHistory
                            },
                            shape = RoundedCornerShape(MobsterCorners.control),
                            color = MaterialTheme.colorScheme.surfaceVariant
                        ) {
                            Row(Modifier.padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.sm),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                Icon(icon, null, modifier = Modifier.size(17.dp))
                                Text(label,
                                    style = MaterialTheme.typography.labelMedium)
                            }
                        }
                    }
                }
            }
        }
        item {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                personalizedFeedCategories(context).forEach { category ->
                    Surface(
                        onClick = {
                            val term = if (category == "For you") {
                                val watched = context.getSharedPreferences("mobster_discovery", 0)
                                    .getString("watched_titles", "").orEmpty()
                                val topic = watched.split("\\n").take(12)
                                    .flatMap { it.lowercase().split(Regex("[^a-z0-9]+")) }
                                    .filter { it.length > 3 }
                                    .groupingBy { it }.eachCount().entries
                                    .sortedByDescending { it.value }.take(3).joinToString(" ") { it.key }
                                if (topic.isBlank()) "popular videos" else "$topic videos"
                            } else "$category videos"
                            query = term
                            feedQuery = term
                            FeedEngagement.record(context, "search", "", term)
                            page = 0; hasMore = true
                            scope.launch { load(term, 0, false) }
                        },
                        shape = RoundedCornerShape(MobsterCorners.control),
                        color = if ((category == "For you" && feedQuery == "popular videos") ||
                            (category != "For you" && feedQuery == "$category videos")) {
                            MaterialTheme.colorScheme.primaryContainer
                        } else MaterialTheme.colorScheme.surfaceVariant
                    ) {
                        Text(category, Modifier.heightIn(min = MobsterTouchTarget.minimum).padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xs),
                            style = MaterialTheme.typography.labelLarge,
                            color = if ((category == "For you" && feedQuery == "popular videos") ||
                                (category != "For you" && feedQuery == "$category videos")) {
                                MaterialTheme.colorScheme.onPrimaryContainer
                            } else MaterialTheme.colorScheme.onSurface)
                    }
                }
            }
        }
        item {
            Text(message, style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (videos.isEmpty() && playlists.isEmpty() && loading) {
            items(4, key = { "initial-skeleton-$it" }) { FeedSkeletonCard() }
        }
        items(playlists, key = { "playlist:${it.url}" }) { playlist ->
            Card(
                modifier = Modifier.fillMaxWidth().clickable {
                    context.startActivity(Intent(context, SearchActivity::class.java).apply {
                        putExtra(SearchActivity.EXTRA_ANALYZE_URL, playlist.url)
                        putExtra(SearchActivity.EXTRA_TITLE, playlist.title)
                    })
                },
                shape = RoundedCornerShape(MobsterCorners.card),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
            ) {
                Row(Modifier.fillMaxWidth().padding(MobsterSpacing.sm),
                    horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm),
                    verticalAlignment = Alignment.CenterVertically) {
                    AsyncImage(model = playlist.thumbnail.ifBlank { null }, contentDescription = playlist.title,
                        modifier = Modifier.size(width = 124.dp, height = 84.dp),
                        contentScale = ContentScale.Crop)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                        Text("PLAYLIST · ${playlist.platform}", style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary)
                        Text(playlist.title, style = MaterialTheme.typography.titleSmall,
                            fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text("${playlist.uploader.ifBlank { playlist.platform }} · " +
                            (if (playlist.videoCount > 0) "${playlist.videoCount} videos" else "Playlist"),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text("Tap once to queue entire playlist", style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
        items(videos, key = { it.url }) { video ->
            Box(Modifier.animateItem()) {
            FeedVideoCard(
                video = video,
                isPlaying = activePlayer?.url == video.url,
                isFullscreen = fullscreenPlayerUrl == video.url,
                onFullscreenChange = { fullscreenPlayerUrl = if (it) video.url else "" },
                onClosePlayer = {
                    fullscreenPlayerUrl = ""
                    context.startService(Intent(context, MobsterPlaybackService::class.java).setAction(MobsterPlaybackService.ACTION_STOP_PLAYBACK))
                    manuallyClosedVideo = activePlayer?.url.orEmpty()
                    activePlayer = null
                },
                onLike = {
                    val selected = FeedEngagement.toggleReaction(context, "like", video.url, video.title,
                        video.uploader, video.platform, feedQuery, surface = "home",
                        duration = video.duration.toLong(), position = videos.indexOf(video),
                        thumbnail = video.thumbnail)
                    Toast.makeText(context, if (selected) "Added to your likes" else "Like removed", Toast.LENGTH_SHORT).show()
                },
                onDislike = {
                    val selected = FeedEngagement.toggleReaction(context, "dislike", video.url, video.title,
                        video.uploader, video.platform, feedQuery, surface = "home",
                        duration = video.duration.toLong(), position = videos.indexOf(video),
                        thumbnail = video.thumbnail)
                    Toast.makeText(context, if (selected) "Feedback saved · showing less like this" else "Dislike removed", Toast.LENGTH_SHORT).show()
                },
                onSave = {
                    val saved = FeedEngagement.toggleSaved(context, video.url, video.title,
                        video.uploader, video.platform, feedQuery, surface = "home",
                        duration = video.duration.toLong(), position = videos.indexOf(video),
                        thumbnail = video.thumbnail)
                    Toast.makeText(context, if (saved) "Saved to your collection" else "Removed from saved videos", Toast.LENGTH_SHORT).show()
                },
                onNotInterested = {
                    FeedEngagement.record(context, "not_interested", video.url, video.title,
                        video.uploader, video.platform, feedQuery, duration = video.duration.toLong(),
                        surface = "home", position = videos.indexOf(video), thumbnail = video.thumbnail)
                    Toast.makeText(context, "Got it · we'll show you less like this", Toast.LENGTH_SHORT).show()
                },
                onPlay = {
                    FeedEngagement.record(context, "watch_start", video.url, video.title, video.uploader, video.platform, feedQuery, duration = video.duration.toLong(), surface = "home", position = videos.indexOf(video), thumbnail = video.thumbnail)
                    rememberWatched(context, video.title)
                    // Reuse the player composable in a full-screen overlay. No
                    // separate Activity is launched, so Home remains underneath.
                    manuallyClosedVideo = ""
                    activePlayer = video
                },
                onDownload = { downloadTarget = video },
                onOpen = {
                    context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                        putExtra(BrowserActivity.EXTRA_START_URL, video.url)
                    })
                },
                onCopy = { copyFeedLink(context, video.url) }
            )
            }
        }
        if (videos.isNotEmpty() && loading) {
            items(2, key = { "append-skeleton-$it" }) { FeedSkeletonCard() }
        }
        item {
            when {
                loading -> Text("Loading more videos…", Modifier.fillMaxWidth().padding(8.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                retryScheduled -> Text("Finding more videos…", Modifier.fillMaxWidth().padding(8.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                hasMore && videos.isNotEmpty() -> Surface(
                    onClick = { scope.launch { load(query, page + 1, true) } },
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant
                ) {
                    Text("Load more videos", Modifier.padding(15.dp),
                        style = MaterialTheme.typography.labelLarge,
                        color = MaterialTheme.colorScheme.onSurface,
                        textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                }
                videos.isNotEmpty() || playlists.isNotEmpty() -> Text("You're all caught up.", Modifier.fillMaxWidth().padding(8.dp),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                !loading -> Surface(
                    onClick = {
                        page = 0
                        hasMore = true
                        scope.launch { load(feedQuery, 0, false) }
                    },
                    modifier = Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum),
                    shape = RoundedCornerShape(MobsterCorners.card),
                    color = MaterialTheme.colorScheme.surfaceVariant
                ) {
                    Column(Modifier.padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                        Text("No videos loaded", style = MaterialTheme.typography.titleMedium)
                        Text(
                            message.ifBlank { "Discovery returned no videos. Check your connection and retry." },
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        Text("Retry discovery", style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
    }
    if (refreshing) {
        androidx.compose.material3.LinearProgressIndicator(
            modifier = Modifier.align(Alignment.TopCenter).fillMaxWidth()
        )
    }
    }
    downloadTarget?.let { video ->
        val cookie = runCatching { CookieManager.getInstance().getCookie(video.url).orEmpty() }.getOrDefault("")
        val headers = JSONObject().apply {
            put("referer", video.url)
            put("user-agent", runCatching { android.webkit.WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
            if (cookie.isNotBlank()) put("cookie", cookie)
        }.toString()
        DownloadOptionsSheet(
            url = video.url,
            mediaTitle = video.title,
            onDismiss = { downloadTarget = null },
            headersJson = headers,
            thumbnailUrl = video.thumbnail
        )
    }
}

private fun formatFeedCount(value: Long): String = when {
    value >= 1_000_000_000L -> String.format(java.util.Locale.US, "%.1fB", value / 1_000_000_000.0)
    value >= 1_000_000L -> String.format(java.util.Locale.US, "%.1fM", value / 1_000_000.0)
    value >= 1_000L -> String.format(java.util.Locale.US, "%.1fK", value / 1_000.0)
    else -> value.toString()
}

private fun fetchWebSuggestions(query: String): List<String> {
    val connection = (URL("https://suggestqueries.google.com/complete/search?client=firefox&q=" +
        Uri.encode(query)).openConnection() as HttpURLConnection).apply {
        connectTimeout = 2500
        readTimeout = 2500
        requestMethod = "GET"
        setRequestProperty("User-Agent", "Mobster/1.0")
    }
    return try {
        val body = connection.inputStream.bufferedReader().use { it.readText() }
        val root = org.json.JSONArray(body)
        val values = root.optJSONArray(1) ?: return emptyList()
        buildList {
            for (i in 0 until values.length()) {
                val value = values.optString(i).trim()
                if (value.isNotBlank()) add(value)
            }
        }.distinct().take(6)
    } catch (_: Exception) {
        emptyList()
    } finally {
        connection.disconnect()
    }
}

private suspend fun regionalDiscoveryLabel(context: Context): String =
    withContext(Dispatchers.IO) {
        val country = java.util.Locale.getDefault()
            .getDisplayCountry(java.util.Locale.ENGLISH).ifBlank { "India" }
        val granted = androidx.core.content.ContextCompat.checkSelfPermission(
            context, android.Manifest.permission.ACCESS_COARSE_LOCATION
        ) == android.content.pm.PackageManager.PERMISSION_GRANTED
        if (!granted) return@withContext country

        val manager = context.getSystemService(Context.LOCATION_SERVICE) as? android.location.LocationManager
            ?: return@withContext country
        val location = listOf(
            android.location.LocationManager.NETWORK_PROVIDER,
            android.location.LocationManager.PASSIVE_PROVIDER
        ).mapNotNull { provider ->
            runCatching { manager.getLastKnownLocation(provider) }.getOrNull()
        }.maxByOrNull { it.time }?.takeIf {
            it.time > 0L && System.currentTimeMillis() - it.time <= 7L * 24L * 60L * 60L * 1_000L
        } ?: return@withContext country

        val address = runCatching {
            @Suppress("DEPRECATION")
            android.location.Geocoder(context, java.util.Locale.getDefault())
                .getFromLocation(location.latitude, location.longitude, 1)
                ?.firstOrNull()
        }.getOrNull()
        val locality = address?.locality ?: address?.subAdminArea ?: address?.adminArea
        listOf(locality, address?.adminArea, country)
            .filterNotNull().map { it.trim() }.filter { it.isNotBlank() }.distinct()
            .joinToString(" ").ifBlank { country }
    }

private fun findMobsterActivity(context: Context): android.app.Activity? {
    var current: android.content.Context = context
    while (true) {
        if (current is android.app.Activity) return current
        val wrapper = current as? android.content.ContextWrapper ?: return null
        current = wrapper.baseContext
    }
}

private fun homeCreatorKey(video: FeedVideo): String =
    "${video.platform}:" + video.channelId.ifBlank { video.channelUrl }.ifBlank { video.uploader }

private fun isHomeCreatorFollowed(context: Context, key: String): Boolean =
    key.isNotBlank() && context.getSharedPreferences("mobster_creator_follows", 0)
        .getStringSet("followed", mutableSetOf<String>()).orEmpty().contains(key)

private fun setHomeCreatorFollowed(context: Context, key: String, followed: Boolean) {
    if (key.isBlank()) return
    val prefs = context.getSharedPreferences("mobster_creator_follows", 0)
    val values = prefs.getStringSet("followed", mutableSetOf<String>()).orEmpty().toMutableSet()
    if (followed) values.add(key) else values.remove(key)
    prefs.edit().putStringSet("followed", values).apply()
}

@Composable
private fun FeedVideoCard(
    video: FeedVideo,
    isPlaying: Boolean,
    isFullscreen: Boolean,
    onFullscreenChange: (Boolean) -> Unit,
    onClosePlayer: () -> Unit,
    onPlay: () -> Unit,
    onLike: () -> Unit,
    onDislike: () -> Unit,
    onSave: () -> Unit,
    onNotInterested: () -> Unit,
    onDownload: () -> Unit,
    onOpen: () -> Unit,
    onCopy: () -> Unit
) {
    val context = LocalContext.current
    val accountToken by YouTubeAccountSession.accessToken.collectAsState()
    val accountProfileRevision by YouTubeAccountSession.profileRevision.collectAsState()
    val actionScope = rememberCoroutineScope()
    val creatorKey = homeCreatorKey(video)
    var creatorActionBusy by remember(creatorKey) { mutableStateOf(false) }
    var liked by remember(video.url) {
        mutableStateOf(FeedEngagement.isLiked(context, video.url))
    }
    var disliked by remember(video.url) { mutableStateOf(FeedEngagement.isDisliked(context, video.url)) }
    var saved by remember(video.url) { mutableStateOf(FeedEngagement.isSaved(context, video.url)) }
    var satisfaction by remember(video.url) { mutableStateOf(FeedEngagement.satisfaction(context, video.url, "home")) }
    var creatorFollowed by remember(creatorKey) {
        mutableStateOf(
            if (video.platform.contains("youtube", true) && video.channelId.isNotBlank())
                YouTubeAccountClient.isSubscribed(context, video.channelId)
            else isHomeCreatorFollowed(context, creatorKey)
        )
    }
    LaunchedEffect(accountToken, accountProfileRevision, creatorKey, video.url) {
        if (video.platform.contains("youtube", true)) {
            if (accountToken != null) {
                if (video.channelId.isNotBlank()) {
                    creatorFollowed = YouTubeAccountClient.isSubscribed(context, video.channelId)
                }
                liked = FeedEngagement.isLiked(context, video.url) ||
                    YouTubeAccountClient.isVideoLiked(context, video.url)
            } else if (!YouTubeAccountClient.isAccountConnected(context)) {
                creatorFollowed = false
                liked = FeedEngagement.isLiked(context, video.url)
            }
        }
    }
    fun setLiked(next: Boolean) {
        if (liked == next) return
        liked = next
        if (next) disliked = false
        onLike()
        if (video.platform.contains("youtube", true)) {
            val token = accountToken
            if (token != null) {
                val rating = if (next) "like" else "none"
                actionScope.launch {
                    runCatching { YouTubeAccountClient.rateVideo(token, video.url, rating) }
                        .onSuccess {
                            YouTubeAccountClient.updateLikedVideoCache(context, video.url, rating == "like")
                        }
                        .onFailure {
                            Toast.makeText(context, it.localizedMessage ?: "YouTube like action failed.", Toast.LENGTH_LONG).show()
                        }
                }
            } else if (next) {
                Toast.makeText(context, "This like is saved in Mobster. Connect YouTube in Me to like on YouTube too.", Toast.LENGTH_LONG).show()
            }
        }
    }
    var moreExpanded by remember(video.url) { mutableStateOf(false) }
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(MobsterCorners.card),
        color = MaterialTheme.colorScheme.surface
    ) {
        Column(Modifier.fillMaxWidth()) {
            if (isPlaying) {
                val cookie = runCatching { CookieManager.getInstance().getCookie(video.url).orEmpty() }.getOrDefault("")
                val headers = JSONObject().apply {
                    put("referer", video.url)
                    put("user-agent", runCatching { android.webkit.WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
                    if (cookie.isNotBlank()) put("cookie", cookie)
                }.toString()
                ResolvedMediaPlayer(
                    pageUrl = video.url,
                    mediaTitle = video.title,
                    requestHeadersJson = headers,
                    modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f),
                    thumbnailUrl = video.thumbnail,
                    autoplayMuted = false,
                    uploader = video.uploader,
                    platform = video.platform,
                    recommendationSurface = "home",
                    isFullscreen = isFullscreen,
                    onToggleFullscreen = { onFullscreenChange(!isFullscreen) },
                    onDoubleTapLike = { setLiked(true) },
                    // Close the fullscreen Dialog before presenting the feed-owned download sheet;
                    // otherwise the modal sheet is composed underneath the player Dialog.
                    onDownload = {
                        onFullscreenChange(false)
                        onDownload()
                    },
                    onPlaybackStarted = {
                        WatchHistoryStore.record(context, WatchHistoryEntry(
                            url = video.url, title = video.title, thumbnail = video.thumbnail,
                            uploader = video.uploader, platform = video.platform
                        ))
                    }
                )
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xs),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text("Playing in Home · ${video.platform}", style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("Close", Modifier.clickable(onClick = onClosePlayer).padding(8.dp),
                        style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
                }
            } else {
            Box {
                AsyncImage(
                    model = video.thumbnail.ifBlank { null },
                    contentDescription = video.title,
                    modifier = Modifier.fillMaxWidth().aspectRatio(16f / 9f)
                        .clip(RoundedCornerShape(MobsterCorners.card))
                        .background(MaterialTheme.colorScheme.surfaceVariant)
                        .pointerInput(video.url, liked) {
                            detectTapGestures(onTap = { onPlay() }, onDoubleTap = { setLiked(true) })
                        },
                    contentScale = ContentScale.Crop
                )
                if (video.thumbnail.isBlank()) {
                    Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)
                        .clip(RoundedCornerShape(14.dp))
                        .background(MaterialTheme.colorScheme.surfaceVariant)
                        .pointerInput(video.url, liked) {
                            detectTapGestures(onTap = { onPlay() }, onDoubleTap = { setLiked(true) })
                        }, contentAlignment = Alignment.Center) {
                        Icon(Icons.Outlined.PlayArrow, contentDescription = "Play video",
                            modifier = Modifier.size(54.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                if (video.duration > 0) {
                    Surface(
                        modifier = Modifier.align(Alignment.BottomStart).padding(10.dp),
                        shape = RoundedCornerShape(6.dp),
                        color = androidx.compose.ui.graphics.Color.Black.copy(alpha = 0.78f)
                    ) {
                        Text(
                            "${video.duration / 60}:${(video.duration % 60).toString().padStart(2, '0')}",
                            Modifier.padding(horizontal = 7.dp, vertical = 4.dp),
                            color = androidx.compose.ui.graphics.Color.White,
                            style = MaterialTheme.typography.labelSmall
                        )
                    }
                }
                Surface(
                    modifier = Modifier.align(Alignment.BottomEnd).padding(10.dp),
                    shape = RoundedCornerShape(6.dp),
                    color = androidx.compose.ui.graphics.Color.Black.copy(alpha = 0.75f)
                ) {
                    Text(video.platform, Modifier.padding(horizontal = 9.dp, vertical = 5.dp),
                        color = androidx.compose.ui.graphics.Color.White,
                        style = MaterialTheme.typography.labelSmall)
                }
                IconButton(
                    onClick = onPlay,
                    modifier = Modifier.align(Alignment.Center).size(52.dp)
                        .background(androidx.compose.ui.graphics.Color.Black.copy(alpha = 0.48f),
                            RoundedCornerShape(50))
                ) {
                    Icon(Icons.Outlined.PlayArrow, contentDescription = "Play",
                        tint = androidx.compose.ui.graphics.Color.White, modifier = Modifier.size(32.dp))
                }
            }
            }
            Row(
                Modifier.fillMaxWidth().padding(start = MobsterSpacing.md, end = MobsterSpacing.xs, top = MobsterSpacing.sm, bottom = MobsterSpacing.sm),
                verticalAlignment = Alignment.Top
            ) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(video.title, style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(video.platform, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Row(verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                        if (video.creatorAvatar.isNotBlank()) {
                            AsyncImage(model = video.creatorAvatar, contentDescription = "Creator avatar",
                                modifier = Modifier.size(34.dp).clip(CircleShape),
                                contentScale = ContentScale.Crop)
                        } else {
                            Surface(modifier = Modifier.size(34.dp), shape = CircleShape,
                                color = MaterialTheme.colorScheme.surfaceVariant) {
                                Box(contentAlignment = Alignment.Center) {
                                    Text(video.uploader.firstOrNull()?.uppercase() ?: "•",
                                        style = MaterialTheme.typography.labelLarge)
                                }
                            }
                        }
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(1.dp)) {
                            Text(video.uploader.ifBlank { "Creator unavailable" },
                                modifier = Modifier.clickable(enabled = video.channelUrl.startsWith("https://") ||
                                    video.channelUrl.startsWith("http://")) {
                                    runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(video.channelUrl))) }
                                },
                                style = MaterialTheme.typography.labelMedium, maxLines = 1,
                                overflow = TextOverflow.Ellipsis)
                            if (video.creatorFollowers > 0) Text(
                                "${formatFeedCount(video.creatorFollowers)} ${if (video.platform.contains("youtube", true)) "subscribers" else "followers"}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Surface(
                            onClick = {
                                if (video.platform.contains("youtube", true)) {
                                    val token = accountToken
                                    if (token.isNullOrBlank()) {
                                        Toast.makeText(context, "Connect YouTube in Me to subscribe to this channel.", Toast.LENGTH_LONG).show()
                                    } else if (!creatorActionBusy) {
                                        val next = !creatorFollowed
                                        actionScope.launch {
                                            creatorActionBusy = true
                                            try {
                                                YouTubeAccountClient.setSubscription(token, video.channelId, next)
                                                YouTubeAccountClient.updateSubscriptionCache(context, video.channelId, next, video.uploader)
                                                creatorFollowed = next
                                                Toast.makeText(context, if (next) "Subscribed on YouTube" else "Unsubscribed on YouTube", Toast.LENGTH_SHORT).show()
                                            } catch (error: Exception) {
                                                Toast.makeText(context, error.localizedMessage ?: "YouTube subscription failed.", Toast.LENGTH_LONG).show()
                                            } finally {
                                                creatorActionBusy = false
                                            }
                                        }
                                    }
                                } else {
                                    creatorFollowed = !creatorFollowed
                                    setHomeCreatorFollowed(context, creatorKey, creatorFollowed)
                                }
                            },
                            enabled = video.uploader.isNotBlank() && !creatorActionBusy,
                            shape = RoundedCornerShape(50),
                            color = if (creatorFollowed) MaterialTheme.colorScheme.surfaceVariant
                                else MaterialTheme.colorScheme.primary
                        ) {
                            Text(if (creatorActionBusy) "…" else if (creatorFollowed) "Following" else if (video.platform.contains("youtube", true)) "Subscribe" else "Follow",
                                Modifier.padding(horizontal = 14.dp, vertical = 7.dp),
                                style = MaterialTheme.typography.labelMedium,
                                color = if (creatorFollowed) MaterialTheme.colorScheme.onSurfaceVariant
                                    else MaterialTheme.colorScheme.onPrimary)
                        }
                    }
                    val sourceStats = buildList {
                        if (video.viewCount > 0) add("${formatFeedCount(video.viewCount)} views")
                        if (video.likeCount > 0) add("${formatFeedCount(video.likeCount)} likes")
                    }
                    if (sourceStats.isNotEmpty()) {
                        Text(sourceStats.joinToString(" · "), style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                            overflow = TextOverflow.Ellipsis)
                    }
                }
            }
            Row(
                Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.xs, vertical = MobsterSpacing.xxs),
                horizontalArrangement = Arrangement.spacedBy(0.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                FeedActionButton(if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                    "Like", liked, Color(0xFFFF315D), modifier = Modifier.weight(1f)) {
                    setLiked(!liked)
                }
                FeedActionButton(Icons.Outlined.ThumbDown, "Dislike", disliked,
                    modifier = Modifier.weight(1f)) {
                    disliked = !disliked
                    if (disliked) liked = false
                    onDislike()
                    if (video.platform.contains("youtube", true)) {
                        val token = accountToken
                        if (token != null) {
                            val rating = if (disliked) "dislike" else "none"
                            actionScope.launch {
                            runCatching {
                                YouTubeAccountClient.rateVideo(token, video.url, rating)
                            }.onSuccess {
                                YouTubeAccountClient.updateLikedVideoCache(context, video.url, false)
                            }.onFailure {
                                Toast.makeText(context, it.localizedMessage ?: "YouTube rating action failed.", Toast.LENGTH_LONG).show()
                            }
                            }
                        }
                    }
                }
                FeedActionButton(Icons.Outlined.Download, "Download", modifier = Modifier.weight(1f)) { onDownload() }
                FeedActionButton(Icons.Outlined.Share, "Share", modifier = Modifier.weight(1f)) {
                    FeedEngagement.record(context, "share_intent", video.url, video.title,
                        video.uploader, video.platform, surface = "home",
                        duration = video.duration.toLong())
                    val send = Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, video.url)
                    }
                    context.startActivity(Intent.createChooser(send, "Share video"))
                }
                Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
                    IconButton(onClick = { moreExpanded = true }, modifier = Modifier.size(MobsterTouchTarget.minimum)) {
                        Icon(
                            Icons.Outlined.MoreVert,
                            contentDescription = "More video actions",
                            tint = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    DropdownMenu(
                        expanded = moreExpanded,
                        onDismissRequest = { moreExpanded = false }
                    ) {
                        DropdownMenuItem(
                            text = { Text("Dislike") },
                            leadingIcon = { Icon(Icons.Outlined.ThumbDown, contentDescription = null) },
                            onClick = {
                                moreExpanded = false
                                disliked = !disliked
                                if (disliked) liked = false
                                onDislike()
                            }
                        )
                        DropdownMenuItem(
                            text = { Text(if (saved) "Remove from saved" else "Save") },
                            leadingIcon = { Icon(Icons.Outlined.BookmarkBorder, contentDescription = null) },
                            onClick = {
                                moreExpanded = false
                                saved = !saved
                                onSave()
                            }
                        )
                        DropdownMenuItem(
                            text = { Text(if (satisfaction == "positive") "Undo: Helpful" else "Helpful") },
                            leadingIcon = { Icon(Icons.Outlined.ThumbUp, contentDescription = null) },
                            onClick = {
                                moreExpanded = false
                                satisfaction = FeedEngagement.setSatisfaction(
                                    context, video.url, video.title, video.uploader, video.platform,
                                    surface = "home", duration = video.duration.toLong(),
                                    position = -1, thumbnail = video.thumbnail, positive = true
                                )
                            }
                        )
                        DropdownMenuItem(
                            text = { Text(if (satisfaction == "negative") "Undo: Not helpful" else "Not helpful") },
                            leadingIcon = { Icon(Icons.Outlined.ThumbDown, contentDescription = null) },
                            onClick = {
                                moreExpanded = false
                                satisfaction = FeedEngagement.setSatisfaction(
                                    context, video.url, video.title, video.uploader, video.platform,
                                    surface = "home", duration = video.duration.toLong(),
                                    position = -1, thumbnail = video.thumbnail, positive = false
                                )
                            }
                        )
                        DropdownMenuItem(
                            text = { Text("Not interested") },
                            leadingIcon = { Icon(Icons.Outlined.Block, contentDescription = null) },
                            onClick = { moreExpanded = false; onNotInterested() }
                        )
                        DropdownMenuItem(
                            text = { Text("Open original") },
                            leadingIcon = { Icon(Icons.Outlined.OpenInNew, contentDescription = null) },
                            onClick = { moreExpanded = false; onOpen() }
                        )
                        DropdownMenuItem(
                            text = { Text("Copy link") },
                            leadingIcon = { Icon(Icons.Outlined.ContentCopy, contentDescription = null) },
                            onClick = { moreExpanded = false; onCopy() }
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun FeedActionButton(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    description: String,
    selected: Boolean = false,
    selectedColor: Color = Color.White,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val tint by animateColorAsState(
        targetValue = if (selected) selectedColor else MaterialTheme.colorScheme.onSurfaceVariant,
        label = "feed-action-tint"
    )
    val scale by animateFloatAsState(
        targetValue = if (selected) 1.14f else 1f,
        label = "feed-action-scale"
    )
    IconButton(onClick = onClick, modifier = modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum)) {
        Icon(icon, contentDescription = description, tint = tint,
            modifier = Modifier.size(23.dp).graphicsLayer { scaleX = scale; scaleY = scale })
    }
}


private fun personalizedFeedCategories(context: Context): List<String> {
    val profile = FeedEngagement.profile(context)
    val signals = buildList {
        listOf("watched_titles", "searched_queries", "liked_titles", "saved_titles").forEach { key ->
            val values = profile.optJSONArray(key) ?: return@forEach
            for (i in 0 until values.length()) add(values.optString(i).lowercase())
        }
    }
    if (signals.isEmpty()) return listOf("For you", "Music", "Gaming", "Sports", "Technology", "Comedy")
    val topics = linkedMapOf(
        "Music" to listOf("music", "song", "singer", "album", "concert", "guitar", "piano", "rap"),
        "Gaming" to listOf("game", "gaming", "minecraft", "fortnite", "pubg", "gameplay", "gamer"),
        "Sports" to listOf("sport", "cricket", "football", "soccer", "basketball", "tennis", "ipl"),
        "Technology" to listOf("tech", "android", "iphone", "ai", "coding", "software", "computer"),
        "Comedy" to listOf("comedy", "funny", "standup", "humor", "meme", "prank"),
        "Education" to listOf("learn", "tutorial", "science", "history", "education", "explained"),
        "Film" to listOf("movie", "film", "cinema", "trailer", "actor", "filmmaking")
    )
    val ranked = topics.mapNotNull { (category, terms) ->
        val score = signals.sumOf { signal -> terms.count { term -> signal.contains(term) } }
        if (score > 0) category to score else null
    }.sortedByDescending { it.second }.map { it.first }
    return (listOf("For you") + ranked + listOf("Music", "Gaming", "Sports", "Technology", "Comedy", "Education", "Film"))
        .distinct().take(7)
}

private fun rememberWatched(context: Context, title: String) {
    val prefs = context.getSharedPreferences("mobster_discovery", 0)
    val history = prefs.getString("watched_titles", "").orEmpty().split("\n")
        .filter { it.isNotBlank() }.toMutableList()
    history.remove(title)
    history.add(0, title)
    prefs.edit().putString("watched_titles", history.take(50).joinToString("\n")).apply()
}

private fun copyFeedLink(context: Context, url: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    clipboard.setPrimaryClip(ClipData.newPlainText("Video link", url))
    Toast.makeText(context, "Video link copied", Toast.LENGTH_SHORT).show()
}


@Composable
private fun FeedSkeletonCard() {
    val shape = RoundedCornerShape(MobsterCorners.card)
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = shape,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    ) {
        Column(Modifier.padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
            Box(
                Modifier.fillMaxWidth().height(190.dp).clip(RoundedCornerShape(13.dp))
                    .background(MaterialTheme.colorScheme.surfaceVariant)
            )
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Box(Modifier.size(38.dp).clip(RoundedCornerShape(50))
                    .background(MaterialTheme.colorScheme.surfaceVariant))
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(7.dp)) {
                    Box(Modifier.fillMaxWidth(0.78f).height(12.dp).clip(RoundedCornerShape(8.dp))
                        .background(MaterialTheme.colorScheme.surfaceVariant))
                    Box(Modifier.fillMaxWidth(0.46f).height(10.dp).clip(RoundedCornerShape(8.dp))
                        .background(MaterialTheme.colorScheme.surfaceVariant))
                }
            }
        }
    }
}
