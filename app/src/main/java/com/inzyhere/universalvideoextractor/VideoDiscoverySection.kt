package com.inzyhere.universalvideoextractor

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.webkit.CookieManager
import android.widget.Toast
import java.net.HttpURLConnection
import java.net.URL
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.material.icons.outlined.FavoriteBorder
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Block
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material.ExperimentalMaterialApi
import androidx.compose.material.pullrefresh.PullRefreshIndicator
import androidx.compose.material.pullrefresh.pullRefresh
import androidx.compose.material.pullrefresh.rememberPullRefreshState
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.compose.AsyncImage
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.debounce
import androidx.compose.runtime.snapshotFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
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
    val uploadDate: String = ""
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

@OptIn(ExperimentalMaterialApi::class, FlowPreview::class)
@Composable
fun VideoDiscoverySection(
    modifier: Modifier = Modifier,
    homeReselectKey: Int = 0,
    onSearch: () -> Unit = {}
) {
    val context = LocalContext.current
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
    var failedPage by remember { mutableIntStateOf(-1) }
    var hasMore by remember { mutableStateOf(true) }
    var consecutiveEmptyPages by remember { mutableIntStateOf(0) }
    val listState = rememberLazyListState()
    var message by remember { mutableStateOf("Loading your feed…") }
    var suggestions by remember { mutableStateOf(emptyList<String>()) }
    var refreshing by remember { mutableStateOf(false) }
    var downloadTarget by remember { mutableStateOf<FeedVideo?>(null) }
    var activePlayer by remember { mutableStateOf<FeedVideo?>(null) }
    var playerFullscreen by remember { mutableStateOf(false) }
    var manuallyClosedVideo by remember { mutableStateOf("") }
    LaunchedEffect(activePlayer?.url) { playerFullscreen = false }

    suspend fun load(search: String, requestedPage: Int = 0, append: Boolean = false) {
        if (loading && append) return
        // Claim the loading slot before cache I/O so simultaneous scroll signals
        // cannot start duplicate requests for the same page.
        loading = true
        val requestId = if (append) requestGeneration else ++requestGeneration
        if (!append) {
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
                                        item.optLong("view_count"), item.optLong("like_count"), item.optString("upload_date"))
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
                            videos = (if (append) videos + cachedVideos else cachedVideos).distinctBy { it.url }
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
            val raw = withTimeoutOrNull(18_000L) {
                withContext(Dispatchers.IO) {
                    ensureVidzapPython(context)
                    val profile = FeedEngagement.profile(context)
                    FeedEngagement.addSeenCandidates(profile, videos.map { it.url })
                    Python.getInstance().getModule("feed_bridge")
                        .callAttr("search_videos", search, 24, requestedPage, profile.toString(), "home").toString()
                }
            } ?: throw IllegalStateException("Feed sources took too long to respond. Tap Load more to retry.")
            if (requestId != requestGeneration) return
            val json = JSONObject(raw)
            if (json.optBoolean("ok")) failedPage = -1
            if (!json.optBoolean("ok")) {
                val canRotateDiscovery = search.trim().equals("popular videos", true)
                if (canRotateDiscovery && consecutiveEmptyPages < 3) {
                    consecutiveEmptyPages += 1
                    page = requestedPage
                    retryPage = requestedPage + 1
                    hasMore = true
                    message = if (videos.isEmpty()) "Searching more video sources…" else "Finding more videos…"
                } else if (videos.isNotEmpty() && canRotateDiscovery) {
                    // Don't declare a generic discovery feed exhausted after one
                    // short run of duplicate/empty lanes. Pause automatic retries
                    // and let the user explicitly request the next topic batch.
                    hasMore = true
                    page = requestedPage
                    failedPage = requestedPage + 1
                    message = "No new results in this batch. Tap Load more to explore another set of topics."
                } else {
                    hasMore = false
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
                            item.optString("upload_date")
                        ))
                    }
                }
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
                val merged = if (append) (videos + found).distinctBy { it.url } else found.distinctBy { it.url }
                val addedCount = if (append) merged.size - videos.size else merged.size
                val canRotateDiscovery = search.trim().equals("popular videos", true) &&
                    json.optBoolean("has_more", false)
                if (addedCount <= 0 && canRotateDiscovery && consecutiveEmptyPages < 3) {
                    // Search indexes can exhaust one lane or return duplicates. Move
                    // to the next topic/offset instead of declaring the feed finished.
                    consecutiveEmptyPages += 1
                    page = requestedPage
                    retryPage = requestedPage + 1
                    hasMore = true
                    message = if (videos.isEmpty()) "Searching more video sources…" else "Finding more videos…"
                } else {
                    if (addedCount > 0) consecutiveEmptyPages = 0
                    hasMore = json.optBoolean("has_more", false) &&
                        (!append || addedCount > 0 || canRotateDiscovery)
                    videos = merged
                    page = requestedPage
                    val durableItems = org.json.JSONArray().apply {
                        merged.takeLast(400).forEach { item ->
                            put(JSONObject().put("id", item.id).put("title", item.title)
                                .put("url", item.url).put("thumbnail", item.thumbnail)
                                .put("uploader", item.uploader).put("duration", item.duration)
                                .put("platform", item.platform).put("view_count", item.viewCount)
                                .put("like_count", item.likeCount).put("upload_date", item.uploadDate))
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
                    if (addedCount <= 0 && canRotateDiscovery && consecutiveEmptyPages >= 3) {
                        hasMore = true
                        failedPage = requestedPage + 1
                        message = "No new results in this batch. Tap Load more to explore another set of topics."
                    }
                }
            }
        } catch (cancelled: kotlinx.coroutines.CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (requestId == requestGeneration) {
                if (append) failedPage = requestedPage
                message = if (videos.isEmpty()) {
                    "Feed unavailable. Check your connection and refresh."
                } else {
                    "Couldn't load more videos. Tap Load more to retry."
                }
            }
            android.util.Log.e("MobsterFeed", "Feed load failed", error)
        } finally {
            if (requestId == requestGeneration) {
                loading = false
                retryPage?.let { nextPage ->
                    scope.launch {
                        delay(220)
                        if (requestId == requestGeneration && !loading) load(search, nextPage, true)
                    }
                }
            }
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
                                item.optLong("view_count"), item.optLong("like_count"), item.optString("upload_date"))
                        )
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
        load(savedQuery, if (restored.isNotEmpty() && savedPage >= 0) savedPage + 1 else 0,
            restored.isNotEmpty() && savedPage >= 0)
    }

    LaunchedEffect(query) {
        val term = query.trim()
        if (term.length < 2) suggestions = emptyList()
        else {
            delay(260)
            suggestions = withContext(Dispatchers.IO) { fetchWebSuggestions(term) }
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
        suggestions = emptyList()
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
            context.startActivity(Intent(context, DiscoverySearchActivity::class.java).apply {
                putExtra(DiscoverySearchActivity.EXTRA_QUERY, value)
            })
        }
    }

    // Select the Home card nearest the viewport centre. Only that card owns
    // the shared player, so scrolling replaces the current source.
    LaunchedEffect(listState, videos, playerFullscreen) {
        // Keep the selected source stable while the full-screen dialog rotates.
        // The underlying LazyColumn must not switch cards during orientation change.
        if (playerFullscreen) return@LaunchedEffect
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
                    playerFullscreen = false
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

    LaunchedEffect(listState, videos.size, hasMore, feedQuery, loading, failedPage) {
        snapshotFlow { listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0 }
            .distinctUntilChanged()
            .collect { lastVisible ->
                val total = listState.layoutInfo.totalItemsCount
                if (!loading && hasMore && videos.isNotEmpty() && total > 0 &&
                    page + 1 != failedPage && lastVisible >= total - 6) {
                    load(feedQuery, page + 1, true)
                }
            }
    }

    val pullRefreshState = rememberPullRefreshState(
        refreshing = refreshing,
        onRefresh = {
            if (!loading) scope.launch {
                refreshing = true
                failedPage = -1
                consecutiveEmptyPages = 0
                page = 0
                hasMore = true
                feedQuery = if (query.isBlank()) "popular videos" else query
                load(feedQuery, 0, false)
                refreshing = false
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
                Column(
                    Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(1.dp)
                ) {
                    Text(
                        "MOBSTER  /  VIDEO",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.primary,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 1.2.sp
                    )
                    Text(
                        "Trending",
                        style = MaterialTheme.typography.displayMedium,
                        color = MaterialTheme.colorScheme.onBackground
                    )
                    Text(
                        "Good videos. Wherever they live.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                Surface(
                    shape = RoundedCornerShape(MobsterCorners.control),
                    color = MaterialTheme.colorScheme.surfaceVariant
                ) {
                    IconButton(
                        onClick = onSearch,
                        modifier = Modifier.size(46.dp)
                    ) {
                        Icon(
                            Icons.Outlined.Search,
                            contentDescription = "Search",
                            tint = MaterialTheme.colorScheme.onSurface
                        )
                    }
                }
            }
        }
        item {
            TextField(
                value = query,
                onValueChange = { query = it },
                modifier = Modifier.fillMaxWidth(),
                singleLine = true,
                shape = RoundedCornerShape(50),
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    disabledContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent
                ),
                placeholder = { Text("Search videos or enter a web address") },
                leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) },
                trailingIcon = {
                    IconButton(enabled = query.isNotBlank(),
                        onClick = { submitFeedSearch(query) }) {
                        Icon(Icons.Outlined.Search, contentDescription = "Search")
                    }
                },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = {
                    if (query.isNotBlank()) submitFeedSearch(query)
                })
            )
            if (suggestions.isNotEmpty()) {
                Surface(
                    modifier = Modifier.fillMaxWidth().padding(top = 5.dp),
                    shape = RoundedCornerShape(MobsterCorners.card),
                    color = MaterialTheme.colorScheme.surfaceVariant
                ) {
                    Column {
                        suggestions.take(6).forEach { suggestion ->
                            Row(
                                Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum).clickable { submitFeedSearch(suggestion) }
                                    .padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xs),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Icon(Icons.Outlined.Search, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(suggestion, Modifier.padding(start = MobsterSpacing.sm), maxLines = 1,
                                    overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                }
            }
        }
        item {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("For you", "Music", "Gaming", "Sports", "Technology", "Comedy").forEach { category ->
                    Surface(
                        onClick = {
                            val term = if (category == "For you") {
                                val watched = context.getSharedPreferences("mobster_discovery", 0)
                                    .getString("watched_titles", "").orEmpty()
                                val topic = watched.split("\n").take(12)
                                    .flatMap { it.lowercase().split(Regex("[^a-z0-9]+")) }
                                    .filter { it.length > 3 }
                                    .groupingBy { it }.eachCount().entries
                                    .sortedByDescending { it.value }.take(3).joinToString(" ") { it.key }
                                if (topic.isBlank()) "popular videos" else "$topic videos"
                            } else "$category videos"
                            query = term
                            feedQuery = term
                            failedPage = -1
                            consecutiveEmptyPages = 0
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
                    Box(Modifier.size(width = 124.dp, height = 84.dp)) {
                        AsyncImage(model = playlist.thumbnail.ifBlank { null }, contentDescription = playlist.title,
                            modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                        if (playlist.videoCount > 0) {
                            Surface(
                                modifier = Modifier.align(Alignment.BottomEnd).padding(4.dp),
                                shape = RoundedCornerShape(6.dp),
                                color = Color.Black.copy(alpha = 0.76f),
                                contentColor = Color.White
                            ) {
                                Text("${playlist.videoCount} videos",
                                    Modifier.padding(horizontal = 6.dp, vertical = 3.dp),
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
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
                isPlaying = activePlayer?.url == video.url && !playerFullscreen,
                onClosePlayer = {
                    playerFullscreen = false
                    context.startService(Intent(context, MobsterPlaybackService::class.java).setAction(MobsterPlaybackService.ACTION_STOP_PLAYBACK))
                    manuallyClosedVideo = activePlayer?.url.orEmpty()
                    activePlayer = null
                },
                onOpenFullscreen = { playerFullscreen = true },
                onStats = { views, likes, _ ->
                    if (views > 0L || likes > 0L) {
                        videos = videos.map { item ->
                            if (item.url == video.url) item.copy(
                                viewCount = if (views > 0L) views else item.viewCount,
                                likeCount = if (likes > 0L) likes else item.likeCount
                            ) else item
                        }
                    }
                },
                onLike = {
                    val selected = FeedEngagement.toggleReaction(context, "like", video.url, video.title,
                        video.uploader, video.platform, feedQuery, surface = "home",
                        duration = video.duration.toLong(), position = videos.indexOf(video))
                    Toast.makeText(context, if (selected) "Added to your likes" else "Like removed", Toast.LENGTH_SHORT).show()
                },
                onDislike = {
                    val selected = FeedEngagement.toggleReaction(context, "dislike", video.url, video.title,
                        video.uploader, video.platform, feedQuery, surface = "home",
                        duration = video.duration.toLong(), position = videos.indexOf(video))
                    Toast.makeText(context, if (selected) "Feedback saved · showing less like this" else "Dislike removed", Toast.LENGTH_SHORT).show()
                },
                onSave = {
                    val saved = FeedEngagement.toggleSaved(context, video.url, video.title,
                        video.uploader, video.platform, feedQuery, surface = "home",
                        duration = video.duration.toLong(), position = videos.indexOf(video))
                    Toast.makeText(context, if (saved) "Saved to your collection" else "Removed from saved videos", Toast.LENGTH_SHORT).show()
                },
                onNotInterested = {
                    FeedEngagement.record(context, "not_interested", video.url, video.title,
                        video.uploader, video.platform, feedQuery, duration = video.duration.toLong(),
                        surface = "home", position = videos.indexOf(video))
                    Toast.makeText(context, "Got it · we'll show you less like this", Toast.LENGTH_SHORT).show()
                },
                onPlay = {
                    FeedEngagement.record(context, "watch_start", video.url, video.title, video.uploader, video.platform, feedQuery, duration = video.duration.toLong(), surface = "home", position = videos.indexOf(video))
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
                hasMore && videos.isNotEmpty() -> Surface(
                    onClick = {
                        failedPage = -1
                        consecutiveEmptyPages = 0
                        scope.launch { load(feedQuery, page + 1, true) }
                    },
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
                        Text("Check your connection or try discovery again.", style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text("Retry discovery", style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
    }
    PullRefreshIndicator(refreshing, pullRefreshState, Modifier.align(Alignment.TopCenter))
    }
    if (playerFullscreen) {
        activePlayer?.let { video ->
            val cookie = runCatching { CookieManager.getInstance().getCookie(video.url).orEmpty() }.getOrDefault("")
            val headers = JSONObject().apply {
                put("referer", video.url)
                put("user-agent", runCatching { android.webkit.WebSettings.getDefaultUserAgent(context) }.getOrDefault(""))
                if (cookie.isNotBlank()) put("cookie", cookie)
            }.toString()
            Dialog(
                onDismissRequest = { playerFullscreen = false },
                properties = DialogProperties(usePlatformDefaultWidth = false)
            ) {
                Box(Modifier.fillMaxSize().background(Color.Black)) {
                    ResolvedMediaPlayer(
                        pageUrl = video.url,
                        mediaTitle = video.title,
                        requestHeadersJson = headers,
                        modifier = Modifier.fillMaxSize(),
                        thumbnailUrl = video.thumbnail,
                        autoplayMuted = false,
                        uploader = video.uploader,
                        platform = video.platform,
                        recommendationSurface = "home",
                        isFullscreen = true,
                        onToggleFullscreen = { playerFullscreen = false },
                        onStats = onStats,
                        onPlaybackStarted = {
                            WatchHistoryStore.record(context, WatchHistoryEntry(
                                url = video.url, title = video.title, thumbnail = video.thumbnail,
                                uploader = video.uploader, platform = video.platform
                            ))
                        }
                    )
                }
            }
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

@Composable
private fun FeedVideoCard(
    video: FeedVideo,
    isPlaying: Boolean,
    onClosePlayer: () -> Unit,
    onOpenFullscreen: () -> Unit,
    onStats: (Long, Long, Long) -> Unit,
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
    var liked by remember(video.url) { mutableStateOf(FeedEngagement.isLiked(context, video.url)) }
    var disliked by remember(video.url) { mutableStateOf(FeedEngagement.isDisliked(context, video.url)) }
    var saved by remember(video.url) { mutableStateOf(FeedEngagement.isSaved(context, video.url)) }
    var moreExpanded by remember(video.url) { mutableStateOf(false) }
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(MobsterCorners.card),
        color = MaterialTheme.colorScheme.surface,
        shadowElevation = 3.dp,
        tonalElevation = 0.dp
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
                    isFullscreen = false,
                    onToggleFullscreen = onOpenFullscreen,
                    onStats = onStats,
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
                        .clip(RoundedCornerShape(topStart = MobsterCorners.card, topEnd = MobsterCorners.card))
                        .background(MaterialTheme.colorScheme.surfaceVariant)
                        .clickable(onClick = onPlay),
                    contentScale = ContentScale.Crop
                )
                if (video.thumbnail.isBlank()) {
                    Box(Modifier.fillMaxWidth().aspectRatio(16f / 9f)
                        .clip(RoundedCornerShape(topStart = MobsterCorners.card, topEnd = MobsterCorners.card))
                        .background(MaterialTheme.colorScheme.surfaceVariant)
                        .clickable(onClick = onPlay), contentAlignment = Alignment.Center) {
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
                    val metadata = buildList {
                        add(video.uploader.ifBlank { video.platform })
                        if (video.viewCount > 0L) add(formatFeedViews(video.viewCount))
                        if (video.likeCount > 0L) add(formatFeedViews(video.likeCount) + " likes")
                        if (video.uploadDate.isNotBlank()) add(formatFeedUploadDate(video.uploadDate))
                    }.distinct().joinToString(" · ")
                    Text(
                        metadata,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1, overflow = TextOverflow.Ellipsis
                    )
                }
            }
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = MobsterSpacing.xs, vertical = MobsterSpacing.xxs),
                horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs),
                verticalAlignment = Alignment.CenterVertically
            ) {
                FeedActionButton(Icons.Outlined.FavoriteBorder, "Like", liked, Color(0xFFFF4F79)) {
                    liked = !liked
                    if (liked) disliked = false
                    onLike()
                }
                FeedActionButton(Icons.Outlined.ThumbDown, "Dislike", disliked, MaterialTheme.colorScheme.secondary) {
                    disliked = !disliked
                    if (disliked) liked = false
                    onDislike()
                }
                FeedActionButton(Icons.Outlined.BookmarkBorder, "Save", saved, MaterialTheme.colorScheme.primary) {
                    saved = !saved
                    onSave()
                }
                FeedActionButton(Icons.Outlined.Download, "Download") { onDownload() }
                FeedActionButton(Icons.Outlined.Share, "Share") {
                    val shareIntent = Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, video.url)
                    }
                    runCatching { context.startActivity(Intent.createChooser(shareIntent, "Share video")) }
                }
                FeedActionButton(Icons.Outlined.ContentCopy, "Copy link") { onCopy() }
                Box {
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
    Surface(
        shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.surfaceVariant,
        shadowElevation = 1.dp,
        tonalElevation = 0.dp
    ) {
        IconButton(onClick = onClick, modifier = Modifier.size(42.dp)) {
            Icon(icon, contentDescription = description, tint = tint,
                modifier = Modifier.size(21.dp).graphicsLayer { scaleX = scale; scaleY = scale })
        }
    }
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


private fun formatFeedViews(count: Long): String = when {
    count >= 1_000_000_000L -> String.format(java.util.Locale.US, "%.1fB views", count / 1_000_000_000.0).replace(".0B", "B")
    count >= 1_000_000L -> String.format(java.util.Locale.US, "%.1fM views", count / 1_000_000.0).replace(".0M", "M")
    count >= 1_000L -> String.format(java.util.Locale.US, "%.1fK views", count / 1_000.0).replace(".0K", "K")
    else -> "$count views"
}

private fun formatFeedUploadDate(raw: String): String =
    if (raw.length == 8 && raw.all(Char::isDigit)) {
        "${raw.substring(0, 4)}-${raw.substring(4, 6)}-${raw.substring(6, 8)}"
    } else raw
