package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.TextButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

private data class FeedVideo(
    val id: String, val title: String, val url: String,
    val thumbnail: String, val uploader: String, val duration: Int
)

@Composable
fun VideoDiscoverySection() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf(context.getSharedPreferences("mobster_discovery", 0).getString("last_query", "popular videos") ?: "popular videos") }
    var videos by remember { mutableStateOf(emptyList<FeedVideo>()) }
    var loading by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("Discovering videos…") }

    suspend fun load(search: String) {
        loading = true
        message = "Searching YouTube…"
        try {
            val raw = withContext(Dispatchers.IO) {
                ensureVidzapPython(context)
                Python.getInstance().getModule("feed_bridge").callAttr("search_videos", search, 12).toString()
            }
            val json = JSONObject(raw)
            if (!json.optBoolean("ok")) {
                videos = emptyList()
                message = json.optString("error", "Search failed. Try again.")
            } else {
                val array = json.optJSONArray("videos")
                videos = buildList {
                    if (array != null) for (i in 0 until array.length()) {
                        val item = array.optJSONObject(i) ?: continue
                        val url = item.optString("url")
                        if (url.startsWith("https://") || url.startsWith("http://")) {
                            add(FeedVideo(item.optString("id"), item.optString("title", "Video"),
                                url, item.optString("thumbnail"), item.optString("uploader"), item.optInt("duration")))
                        }
                    }
                }
                context.getSharedPreferences("mobster_discovery", 0).edit().putString("last_query", search).apply()
                message = if (videos.isEmpty()) "No videos found. Try another search." else "Recommended from: " + search + " · " + videos.size + " videos"
            }
        } catch (_: Exception) {
            videos = emptyList()
            message = "Couldn't load discovery. Check your connection and try again."
        } finally {
            loading = false
        }
    }

    LaunchedEffect(Unit) { load(query) }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text("Discover", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            Text("Find videos, then send a result to Mobster's downloader.", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        OutlinedTextField(
            value = query, onValueChange = { query = it }, modifier = Modifier.fillMaxWidth(),
            singleLine = true, shape = RoundedCornerShape(17.dp),
            placeholder = { Text("Search videos or topics") },
            leadingIcon = { Icon(Icons.Outlined.Search, contentDescription = null) },
            trailingIcon = {
                IconButton(enabled = !loading && query.isNotBlank(), onClick = { scope.launch { load(query.trim()) } }) {
                    Icon(Icons.Outlined.Search, contentDescription = "Search videos")
                }
            },
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { if (!loading && query.isNotBlank()) scope.launch { load(query.trim()) } })
        )
        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            listOf("For you", "Music", "Gaming", "Sports", "Movies", "Technology", "Comedy").forEach { category ->
                TextButton(enabled = !loading, onClick = {
                    val term = when (category) {
                        "For you" -> {
                            val watched = context.getSharedPreferences("mobster_discovery", 0)
                                .getString("watched_titles", "").orEmpty()
                            val stopWords = setOf("the", "and", "for", "with", "from", "this", "that", "how",
                                "what", "when", "where", "your", "you", "are", "was", "has", "have", "into")
                            val topic = watched.split("\\n").take(12)
                                .flatMap { it.lowercase().split(Regex("[^a-z0-9]+")) }
                                .filter { it.length > 3 && it !in stopWords }
                                .groupingBy { it }.eachCount()
                                .entries.sortedByDescending { it.value }.take(3)
                                .joinToString(" ") { it.key }
                            if (topic.isBlank()) "popular videos" else "$topic videos"
                        }
                        else -> "$category videos"
                    }
                    query = term
                    scope.launch { load(term) }
                }) { Text(category) }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(message, modifier = Modifier.weight(1f), style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis)
            IconButton(enabled = !loading, onClick = { scope.launch { load(query.ifBlank { "popular videos" }) } }) {
                if (loading) CircularProgressIndicator(Modifier.size(19.dp), strokeWidth = 2.dp)
                else Icon(Icons.Outlined.Refresh, contentDescription = "Refresh feed")
            }
        }
        videos.forEach { video ->
            Card(
                onClick = {
                    val prefs = context.getSharedPreferences("mobster_discovery", 0)
                    val history = prefs.getString("watched_titles", "").orEmpty().split("\n")
                        .filter { it.isNotBlank() }.toMutableList()
                    history.remove(video.title)
                    history.add(0, video.title)
                    prefs.edit().putString("watched_titles", history.take(30).joinToString("\n")).apply()
                    context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                        putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, video.url)
                        putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, video.title)
                    })
                },
                modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(19.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
            ) {
                Row(Modifier.padding(10.dp), horizontalArrangement = Arrangement.spacedBy(12.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    AsyncImage(model = video.thumbnail, contentDescription = video.title,
                        modifier = Modifier.width(126.dp).height(78.dp).clip(RoundedCornerShape(13.dp))
                            .background(MaterialTheme.colorScheme.surface), contentScale = ContentScale.Crop)
                    Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Text(video.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold,
                            maxLines = 2, overflow = TextOverflow.Ellipsis)
                        Text(video.uploader.ifBlank { "YouTube" }, style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                        Text("Check download options  ›", style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
        if (videos.isEmpty() && !loading) {
            Surface(color = MaterialTheme.colorScheme.surfaceVariant, shape = RoundedCornerShape(16.dp)) {
                Text("Search results appear here. Select a video to check available download formats.",
                    Modifier.padding(15.dp), style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}
