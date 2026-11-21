package com.inzyhere.universalvideoextractor

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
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
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Clear
import androidx.compose.material.icons.outlined.ContentPaste
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.SmartDisplay
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import coil.compose.AsyncImage
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import org.json.JSONArray
import java.net.HttpURLConnection
import java.net.URL
import android.net.Uri

private data class DiscoverySearchResult(
    val id: String,
    val title: String,
    val url: String,
    val thumbnail: String,
    val uploader: String,
    val duration: Int,
    val platform: String,
    val viewCount: Long = 0L,
    val likeCount: Long = 0L,
    val subscriberCount: Long = 0L,
    val channelHandle: String = "",
    val avatar: String = "",
    val creatorUrl: String = "",
    val channelId: String = ""
)

private data class DiscoveryPlaylistResult(
    val id: String,
    val title: String,
    val url: String,
    val thumbnail: String,
    val uploader: String,
    val videoCount: Int,
    val platform: String
)

class DiscoverySearchActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val initialQuery = intent.getStringExtra(EXTRA_QUERY).orEmpty()
        setContent {
            val dark = getSharedPreferences("vidzap_settings", 0).getBoolean("dark_mode", false)
            VidzapTheme(dark) {
                DiscoverySearchScreen(initialQuery = initialQuery, onBack = { finish() })
            }
        }
    }

    companion object {
        const val EXTRA_QUERY = "com.inzyhere.mobster.DISCOVERY_QUERY"
    }
}

@Composable
private fun DiscoverySearchScreen(initialQuery: String, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val focusManager = LocalFocusManager.current
    val defaultQuery = initialQuery.ifBlank { "popular videos" }
    var query by remember { mutableStateOf(defaultQuery) }
    var selectedTab by remember { mutableStateOf("All") }
    var results by remember { mutableStateOf(emptyList<DiscoverySearchResult>()) }
    var playlists by remember { mutableStateOf(emptyList<DiscoveryPlaylistResult>()) }
    var suggestions by remember { mutableStateOf(emptyList<String>()) }
    var history by remember { mutableStateOf(readSearchHistory(context)) }
    var loading by remember { mutableStateOf(false) }
    var hasMore by remember { mutableStateOf(false) }
    var page by remember { mutableStateOf(0) }
    var status by remember { mutableStateOf("Search videos, music and creators across supported platforms") }
    var hasSearched by remember { mutableStateOf(false) }
    var searchGeneration by remember { mutableIntStateOf(0) }

    fun surfaceFor(tab: String): String = when (tab) {
        "Videos" -> "videos"
        "Shorts" -> "shorts"
        else -> "search"
    }

    fun openMedia(item: DiscoverySearchResult) {
        val surface = if (selectedTab == "Shorts") "shorts" else "search"
        FeedEngagement.record(context, "watch_start", item.url, item.title,
            item.uploader, item.platform, query, surface = surface)
        if (selectedTab == "Shorts") {
            context.startActivity(Intent(context, ShortsPlayerActivity::class.java).apply {
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_URL, item.url)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_TITLE, item.title)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_THUMBNAIL, item.thumbnail)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_UPLOADER, item.uploader)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_PLATFORM, item.platform)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_DURATION, item.duration)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_VIEWS, item.viewCount)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_LIKES, item.likeCount)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_SUBSCRIBERS, item.subscriberCount)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_CHANNEL_HANDLE, item.channelHandle)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_AVATAR, item.avatar)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_CREATOR_URL, item.creatorUrl)
                putExtra(ShortsPlayerActivity.EXTRA_VIDEO_CHANNEL_ID, item.channelId)
            })
        } else {
            context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, item.url)
                putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, item.title)
                putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, item.thumbnail)
                putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, item.uploader)
                putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, item.platform)
            })
        }
    }

    fun downloadMedia(item: DiscoverySearchResult) {
        context.startActivity(Intent(context, SearchActivity::class.java).apply {
            putExtra(SearchActivity.EXTRA_ANALYZE_URL, item.url)
            putExtra(SearchActivity.EXTRA_TITLE, item.title)
        })
    }

    fun runSearch(term: String, tab: String = selectedTab, append: Boolean = false) {
        val clean = term.trim()
        if (clean.isBlank() || (append && loading)) return
        val candidateAddress = if (clean.startsWith("http://", true) || clean.startsWith("https://", true)) {
            clean
        } else {
            "https://$clean"
        }
        val parsed = runCatching { Uri.parse(candidateAddress) }.getOrNull()
        val host = parsed?.host.orEmpty().lowercase().removePrefix("www.")
        val validDomain = Regex("^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,63}$")
            .matches(host)
        val webAddress = parsed != null &&
            (parsed.scheme.equals("http", true) || parsed.scheme.equals("https", true)) &&
            validDomain && !clean.any { it.isWhitespace() }
        if (webAddress) {
            if (isDirectMediaPageUrl(candidateAddress)) {
                context.startActivity(Intent(context, SearchActivity::class.java).apply {
                    putExtra(SearchActivity.EXTRA_ANALYZE_URL, candidateAddress)
                })
            } else {
                context.startActivity(Intent(context, BrowserActivity::class.java).apply {
                    putExtra(BrowserActivity.EXTRA_START_URL, candidateAddress)
                })
            }
            return
        }
        query = clean
        selectedTab = tab
        hasSearched = true
        focusManager.clearFocus()
        suggestions = emptyList()
        if (!append) {
            page = 0
            results = emptyList()
            playlists = emptyList()
            history = saveSearchHistory(context, clean)
            FeedEngagement.record(context, "search", "", clean, topic = tab.lowercase())
        }
        if (!append) searchGeneration += 1
        val requestId = searchGeneration
        loading = true
        status = if (append) "Loading more results…" else "Searching across platforms…"
        scope.launch {
            try {
                val raw = withContext(Dispatchers.IO) {
                    ensureVidzapPython(context)
                    val profile = FeedEngagement.profile(context)
                    profile.put("seen_urls", JSONArray(results.map { it.url }))
                    Python.getInstance().getModule("feed_bridge")
                        .callAttr("search_videos", clean, 24, if (append) page + 1 else 0,
                            profile.toString(), surfaceFor(tab)).toString()
                }
                val json = JSONObject(raw)
                if (requestId != searchGeneration) return@launch
                if (!json.optBoolean("ok")) {
                    if (!append) results = emptyList()
                    status = json.optString("error", "No results found. Try another search.")
                    hasMore = false
                } else {
                    val playlistArray = json.optJSONArray("playlists") ?: JSONArray()
                    val foundPlaylists = buildList {
                        for (index in 0 until playlistArray.length()) {
                            val item = playlistArray.optJSONObject(index) ?: continue
                            val url = item.optString("url")
                            if (!url.startsWith("https://") && !url.startsWith("http://")) continue
                            add(DiscoveryPlaylistResult(
                                item.optString("id", url),
                                item.optString("title", "Playlist"),
                                url,
                                item.optString("thumbnail"),
                                item.optString("uploader"),
                                item.optInt("playlist_count"),
                                item.optString("platform", "YouTube")
                            ))
                        }
                    }
                    playlists = (if (append) playlists + foundPlaylists else foundPlaylists).distinctBy { it.url }
                    val array = json.optJSONArray("videos") ?: JSONArray()
                    val found = buildList {
                        for (index in 0 until array.length()) {
                            val item = array.optJSONObject(index) ?: continue
                            val url = item.optString("url")
                            if (!url.startsWith("https://") && !url.startsWith("http://")) continue
                            add(DiscoverySearchResult(
                                item.optString("id", url),
                                item.optString("title", "Video"),
                                url,
                                item.optString("thumbnail"),
                                item.optString("uploader"),
                                item.optInt("duration"),
                                item.optString("platform", "Video"),
                                item.optLong("view_count"),
                                item.optLong("like_count"),
                                item.optLong("subscriber_count"),
                                item.optString("channel_handle"),
                                item.optString("avatar"),
                                item.optString("creator_url"),
                                item.optString("channel_id")
                            ))
                        }
                    }
                    results = (if (append) results + found else found).distinctBy { it.url }
                    page = if (append) page + 1 else 0
                    hasMore = json.optBoolean("has_more", false)
                    val sourceArray = json.optJSONArray("sources") ?: JSONArray()
                    val sourceNames = buildList {
                        for (index in 0 until sourceArray.length()) {
                            sourceArray.optString(index).takeIf { it.isNotBlank() }?.let(::add)
                        }
                    }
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
                    }.ifEmpty { sourceNames }
                    val providerErrors = json.optJSONArray("provider_errors") ?: JSONArray()
                    val unavailable = buildList {
                        for (index in 0 until minOf(providerErrors.length(), 3)) {
                            providerErrors.optString(index).takeIf { it.isNotBlank() }?.let(::add)
                        }
                    }
                    status = if (results.isEmpty() && playlists.isEmpty()) "No results found. Try a different phrase."
                        else buildString {
                            append("${results.size} results · ")
                            append(sourceSummary.size)
                            append(if (sourceSummary.size == 1) " source" else " sources")
                            if (sourceSummary.isNotEmpty()) append(" · ").append(sourceSummary.joinToString(", "))
                            if (unavailable.isNotEmpty()) {
                                append(" · Some platforms unavailable: ")
                                append(unavailable.joinToString(" · "))
                            }
                        }
                }
            } catch (error: Exception) {
                if (requestId == searchGeneration) {
                    status = "Search failed. Check your connection and try again."
                    android.util.Log.e("MobsterSearch", "Discovery search failed", error)
                }
            } finally {
                if (requestId == searchGeneration) loading = false
            }
        }
    }

    LaunchedEffect(query) {
        val term = query.trim()
        if (term.length < 2 || hasSearched && term == initialQuery) {
            suggestions = emptyList()
        } else {
            delay(240)
            suggestions = withContext(Dispatchers.IO) { fetchDiscoverySuggestions(term) }
        }
    }

    LaunchedEffect(initialQuery) {
        runSearch(defaultQuery)
    }

    BackHandler(onBack = onBack)

    Column(
        Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)
            .statusBarsPadding().navigationBarsPadding()
    ) {
        Row(
            Modifier.fillMaxWidth().padding(start = MobsterSpacing.xxs, end = MobsterSpacing.sm, top = MobsterSpacing.xs, bottom = MobsterSpacing.xs).heightIn(min = MobsterTouchTarget.minimum),
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.Outlined.ArrowBack, contentDescription = "Back")
            }
            TextField(
                value = query,
                onValueChange = { query = it; hasSearched = false },
                modifier = Modifier.weight(1f),
                singleLine = true,
                shape = RoundedCornerShape(MobsterCorners.control),
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    disabledContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent
                ),
                placeholder = { Text("Search videos, music or creators") },
                leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) },
                trailingIcon = {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (query.isNotBlank()) IconButton(onClick = { query = ""; results = emptyList(); hasSearched = false }) {
                            Icon(Icons.Outlined.Clear, contentDescription = "Clear search")
                        }
                        IconButton(onClick = {
                            val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                            val pasted = runCatching {
                                clipboard.primaryClip?.takeIf { it.itemCount > 0 }?.getItemAt(0)
                                    ?.coerceToText(context)?.toString()?.trim()
                            }.getOrNull().orEmpty()
                            if (pasted.isNotBlank()) query = pasted
                            else Toast.makeText(context, "Clipboard is empty", Toast.LENGTH_SHORT).show()
                        }) {
                            Icon(Icons.Outlined.ContentPaste, contentDescription = "Paste link")
                        }
                    }
                },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { runSearch(query) })
            )
        }

        if (suggestions.isNotEmpty() && !hasSearched) {
            Surface(
                modifier = Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md),
                shape = RoundedCornerShape(MobsterCorners.card),
                color = MaterialTheme.colorScheme.surfaceVariant
            ) {
                Column {
                    suggestions.take(7).forEach { suggestion ->
                        Row(
                            Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum).clickable { runSearch(suggestion) }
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

        if (!hasSearched && suggestions.isEmpty()) {
            Text("Recent searches", Modifier.padding(start = MobsterSpacing.md, top = MobsterSpacing.md, bottom = MobsterSpacing.xs),
                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (history.isNotEmpty()) {
                history.take(8).forEach { term ->
                    Row(
                        Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum).clickable { runSearch(term) }
                            .padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xs),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Icon(Icons.Outlined.History, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text(term, Modifier.weight(1f).padding(start = 12.dp), maxLines = 1,
                            overflow = TextOverflow.Ellipsis)
                        IconButton(onClick = { history = removeSearchHistory(context, term) }) {
                            Icon(Icons.Outlined.Clear, contentDescription = "Remove search")
                        }
                    }
                }
            } else {
                Text("Your searches will appear here.", Modifier.padding(horizontal = MobsterSpacing.md),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    style = MaterialTheme.typography.bodySmall)
            }
            Text("Explore", Modifier.padding(start = MobsterSpacing.md, top = MobsterSpacing.lg, bottom = MobsterSpacing.xs),
                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Row(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.sm), horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                listOf("Popular videos", "New music", "Gaming", "Comedy").forEach { term ->
                    FilterChip(selected = false, onClick = { runSearch(term) }, label = { Text(term) })
                }
            }
        }

        if (hasSearched) {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.sm, vertical = MobsterSpacing.xs),
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                listOf("All", "Videos", "Shorts").forEach { tab ->
                    FilterChip(
                        selected = selectedTab == tab,
                        onClick = { if (selectedTab != tab) runSearch(query, tab) },
                        label = { Text(tab) },
                        leadingIcon = if (selectedTab == tab) {
                            { Icon(if (tab == "Music") Icons.Outlined.MusicNote else Icons.Outlined.SmartDisplay, null, Modifier.size(16.dp)) }
                        } else null
                    )
                }
            }
        }

        if (hasSearched) {
            Text(status, Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md, vertical = MobsterSpacing.xxs),
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            LazyColumn(
                Modifier.weight(1f).fillMaxWidth(),
                verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm),
                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = MobsterSpacing.sm, vertical = MobsterSpacing.xs)
            ) {
                if (results.isEmpty() && loading) {
                    items(5) {
                        Box(Modifier.fillMaxWidth().height(112.dp).background(
                            MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(MobsterCorners.card)))
                    }
                }
                if (results.isEmpty() && playlists.isEmpty() && !loading) {
                    item {
                        Surface(
                            onClick = { runSearch(query, selectedTab) },
                            modifier = Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum),
                            shape = RoundedCornerShape(MobsterCorners.card),
                            color = MaterialTheme.colorScheme.surfaceVariant
                        ) {
                            Column(Modifier.padding(MobsterSpacing.md), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                                Text("No results found", style = MaterialTheme.typography.titleMedium)
                                Text("Try another search or retry this one.", style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text("Retry search", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
                            }
                        }
                    }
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
                            Box(Modifier.size(width = 112.dp, height = 76.dp)) {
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
                                Text("Tap to download entire playlist", style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.primary)
                            }
                        }
                    }
                }
                items(results, key = { it.url }) { item ->
                    SearchResultCard(item = item, onPlay = { openMedia(item) }, onDownload = { downloadMedia(item) })
                }
                item {
                    if (loading && results.isNotEmpty()) {
                        Row(Modifier.fillMaxWidth().padding(16.dp), horizontalArrangement = Arrangement.Center) {
                            CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.dp)
                        }
                    } else if (hasMore) {
                        Surface(
                            onClick = { runSearch(query, selectedTab, append = true) },
                            modifier = Modifier.fillMaxWidth().heightIn(min = MobsterTouchTarget.minimum),
                            shape = RoundedCornerShape(MobsterCorners.control),
                            color = MaterialTheme.colorScheme.surfaceVariant
                        ) {
                            Text("Load more results", Modifier.padding(MobsterSpacing.md),
                                color = MaterialTheme.colorScheme.onSurface,
                                style = MaterialTheme.typography.labelLarge)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SearchResultCard(
    item: DiscoverySearchResult,
    onPlay: () -> Unit,
    onDownload: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(MobsterCorners.card),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)
    ) {
        Row(Modifier.fillMaxWidth().padding(MobsterSpacing.sm), horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
            Box(Modifier.size(width = 132.dp, height = 88.dp).background(
                MaterialTheme.colorScheme.surfaceVariant, RoundedCornerShape(MobsterCorners.control)
            ).clickable(onClick = onPlay)) {
                if (item.thumbnail.isNotBlank()) {
                    AsyncImage(model = item.thumbnail, contentDescription = item.title,
                        modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                } else {
                    Icon(Icons.Outlined.PlayArrow, null, Modifier.align(Alignment.Center).size(34.dp))
                }
                if (item.duration > 0) {
                    Surface(Modifier.align(Alignment.BottomEnd).padding(5.dp),
                        color = Color.Black.copy(alpha = 0.78f), shape = RoundedCornerShape(5.dp)) {
                        Text(formatSearchDuration(item.duration), Modifier.padding(horizontal = 5.dp, vertical = 2.dp),
                            color = Color.White, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs)) {
                Text(item.title, style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Text(item.uploader.ifBlank { item.platform }, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(item.platform, style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary)
                val metrics = buildList {
                    if (item.viewCount > 0) add(java.text.NumberFormat.getIntegerInstance().format(item.viewCount) + " views")
                    if (item.likeCount > 0) add(java.text.NumberFormat.getIntegerInstance().format(item.likeCount) + " likes")
                }
                if (metrics.isNotEmpty()) {
                    Text(metrics.joinToString(" · "), style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                }
                Spacer(Modifier.weight(1f))
                Row(horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xxs), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = onPlay, modifier = Modifier.size(MobsterTouchTarget.minimum)) {
                        Icon(Icons.Outlined.PlayArrow, contentDescription = "Play")
                    }
                    IconButton(onClick = onDownload, modifier = Modifier.size(MobsterTouchTarget.minimum)) {
                        Icon(Icons.Outlined.Download, contentDescription = "Download")
                    }
                }
            }
        }
    }
}

private fun fetchDiscoverySuggestions(query: String): List<String> {
    val connection = (URL("https://suggestqueries.google.com/complete/search?client=firefox&q=" +
        Uri.encode(query)).openConnection() as HttpURLConnection).apply {
        connectTimeout = 2500
        readTimeout = 2500
        setRequestProperty("User-Agent", "Mobster/1.0")
    }
    return try {
        val root = JSONArray(connection.inputStream.bufferedReader().use { it.readText() })
        val values = root.optJSONArray(1) ?: return emptyList()
        buildList {
            for (index in 0 until values.length()) {
                val value = values.optString(index).trim()
                if (value.isNotBlank()) add(value)
            }
        }.distinct().take(7)
    } catch (_: Exception) {
        emptyList()
    } finally {
        connection.disconnect()
    }
}

private fun readSearchHistory(context: Context): List<String> =
    context.getSharedPreferences("mobster_search", Context.MODE_PRIVATE)
        .getString("history", "").orEmpty().split("\n").filter { it.isNotBlank() }

private fun saveSearchHistory(context: Context, term: String): List<String> {
    val rows = readSearchHistory(context).toMutableList()
    rows.remove(term)
    rows.add(0, term)
    val bounded = rows.take(20)
    context.getSharedPreferences("mobster_search", Context.MODE_PRIVATE)
        .edit().putString("history", bounded.joinToString("\n")).apply()
    return bounded
}

private fun removeSearchHistory(context: Context, term: String): List<String> {
    val rows = readSearchHistory(context).filterNot { it == term }
    context.getSharedPreferences("mobster_search", Context.MODE_PRIVATE)
        .edit().putString("history", rows.joinToString("\n")).apply()
    return rows
}

private fun formatSearchDuration(seconds: Int): String {
    val safe = seconds.coerceAtLeast(0)
    return "${safe / 60}:${(safe % 60).toString().padStart(2, '0')}"
}
