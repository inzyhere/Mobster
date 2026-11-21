package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.clickable
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

data class WatchHistoryEntry(
    val url: String,
    val title: String,
    val thumbnail: String = "",
    val uploader: String = "",
    val platform: String = "Video",
    val watchedAt: Long = System.currentTimeMillis()
)

object WatchHistoryStore {
    private const val PREFS = "mobster_watch_history"
    private const val KEY = "entries"
    private const val MAX_ENTRIES = 500

    fun all(context: Context): List<WatchHistoryEntry> {
        val raw = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY, "[]") ?: "[]"
        return runCatching {
            val array = JSONArray(raw)
            buildList {
                for (index in 0 until array.length()) {
                    val item = array.optJSONObject(index) ?: continue
                    val url = item.optString("url")
                    if (!url.startsWith("https://") && !url.startsWith("http://")) continue
                    add(WatchHistoryEntry(
                        url, item.optString("title", "Video"), item.optString("thumbnail"),
                        item.optString("uploader"), item.optString("platform", "Video"),
                        item.optLong("watchedAt", 0L)
                    ))
                }
            }.sortedByDescending { it.watchedAt }
        }.getOrDefault(emptyList())
    }

    fun record(context: Context, entry: WatchHistoryEntry) {
        val saved = entry.copy(watchedAt = System.currentTimeMillis())
        val updated = all(context).filterNot { it.url == saved.url }.toMutableList()
        updated.add(0, saved)
        save(context, updated.take(MAX_ENTRIES))
        MobsterFirebaseAuth.syncWatchHistoryEntry(context, saved)
    }

    fun importFromCloud(context: Context, entry: WatchHistoryEntry) {
        if (!entry.url.startsWith("https://") && !entry.url.startsWith("http://")) return
        val updated = all(context).filterNot { it.url == entry.url }.toMutableList()
        updated.add(entry)
        save(context, updated.sortedByDescending { it.watchedAt }.take(MAX_ENTRIES))
    }

    fun remove(context: Context, url: String) {
        save(context, all(context).filterNot { it.url == url })
        MobsterFirebaseAuth.removeCloudWatchHistory(url)
    }

    fun clear(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove(KEY).apply()
        MobsterFirebaseAuth.clearCloudWatchHistory()
    }

    private fun save(context: Context, entries: List<WatchHistoryEntry>) {
        val array = JSONArray()
        entries.forEach { e ->
            array.put(JSONObject().apply {
                put("url", e.url); put("title", e.title); put("thumbnail", e.thumbnail)
                put("uploader", e.uploader); put("platform", e.platform); put("watchedAt", e.watchedAt)
            })
        }
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY, array.toString()).apply()
    }
}

@Composable
fun WatchHistoryScreen(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    var entries by remember { mutableStateOf(WatchHistoryStore.all(context)) }
    var savedEntries by remember { mutableStateOf(FeedEngagement.savedEntries(context)) }
    var likedEntries by remember { mutableStateOf(FeedEngagement.likedEntries(context)) }
    var collection by remember { mutableStateOf("history") }
    var query by remember { mutableStateOf("") }
    var menu by remember { mutableStateOf(false) }
    var confirmClear by remember { mutableStateOf(false) }
    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) { entries = WatchHistoryStore.all(context); savedEntries = FeedEngagement.savedEntries(context); likedEntries = FeedEngagement.likedEntries(context) }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    val sourceEntries = when (collection) {
        "liked" -> likedEntries
        "saved" -> savedEntries
        else -> entries
    }
    val filtered = sourceEntries.filter {
        query.isBlank() || it.title.contains(query, true) || it.uploader.contains(query, true) || it.platform.contains(query, true)
    }
    Column(modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md)) {
        Row(Modifier.fillMaxWidth().padding(top = MobsterSpacing.lg, bottom = MobsterSpacing.xs).heightIn(min = MobsterTouchTarget.minimum), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text("YOUR ACTIVITY", style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold)
                Text(when (collection) { "liked" -> "Liked videos"; "saved" -> "Watch later"; else -> "History" },
                    style = MaterialTheme.typography.headlineLarge, fontWeight = FontWeight.Bold)
                Text(when (collection) { "liked" -> "Videos you've liked"; "saved" -> "Videos you've saved"; else -> "Videos you've watched" },
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Box {
                IconButton(onClick = { menu = true }, enabled = entries.isNotEmpty()) {
                    Icon(Icons.Outlined.MoreVert, contentDescription = "History options")
                }
                DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    DropdownMenuItem(text = { Text("Clear all watch history") },
                        leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null) },
                        onClick = { confirmClear = true; menu = false })
                }
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            FilterChip(selected = collection == "history", onClick = { collection = "history" }, label = { Text("History") })
            FilterChip(selected = collection == "liked", onClick = { collection = "liked" }, label = { Text("Liked") })
            FilterChip(selected = collection == "saved", onClick = { collection = "saved" }, label = { Text("Saved") })
        }
        TextField(value = query, onValueChange = { query = it }, modifier = Modifier.fillMaxWidth(),
            singleLine = true, shape = RoundedCornerShape(MobsterCorners.control),
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    disabledContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent
                ), placeholder = { Text("Search watch history") },
            leadingIcon = { Icon(Icons.Outlined.Search, null) })
        if (filtered.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(MobsterSpacing.xl), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                    Icon(Icons.Outlined.History, null, modifier = Modifier.size(42.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    val emptyMessage = when (collection) {
                        "liked" -> "You haven't liked any videos yet"
                        "saved" -> "Your Watch later list is empty"
                        else -> "Your watch history is empty"
                    }
                    Text(if (sourceEntries.isEmpty()) emptyMessage else "No matching videos", style = MaterialTheme.typography.titleMedium)
                    Text(if (sourceEntries.isEmpty()) "Videos you interact with in Mobster will appear here." else "Try another title, creator or platform.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        } else {
            LazyColumn(contentPadding = PaddingValues(top = MobsterSpacing.sm, bottom = MobsterSpacing.xl), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                val groups = filtered.groupBy { historyDayLabel(it.watchedAt) }
                groups.forEach { (day, dayEntries) ->
                    item(key = "header-$day") {
                        Text(day, Modifier.fillMaxWidth().padding(top = MobsterSpacing.xs, bottom = MobsterSpacing.xxs),
                            style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                    }
                    items(dayEntries, key = { it.url }) { entry ->
                        HistoryRow(entry,
                            onPlay = {
                                context.startActivity(Intent(context, VideoPlayerActivity::class.java).apply {
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_URL, entry.url)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, entry.title)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_THUMBNAIL, entry.thumbnail)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_UPLOADER, entry.uploader)
                                    putExtra(VideoPlayerActivity.EXTRA_PLAYER_PLATFORM, entry.platform)
                                })
                            },
                            onRemove = {
                                when (collection) {
                                    "liked" -> { FeedEngagement.removeLike(context, entry.url); likedEntries = FeedEngagement.likedEntries(context) }
                                    "saved" -> { FeedEngagement.removeSaved(context, entry.url); savedEntries = FeedEngagement.savedEntries(context) }
                                    else -> { WatchHistoryStore.remove(context, entry.url); entries = entries.filterNot { it.url == entry.url } }
                                }
                            },
                            removeLabel = when (collection) { "liked" -> "Remove like"; "saved" -> "Remove from Watch later"; else -> "Remove from watch history" }
                        )
                    }
                }
            }
        }
    }
    if (confirmClear) {
        AlertDialog(
            onDismissRequest = { confirmClear = false },
            title = { Text("Clear watch history?") },
            text = { Text("This removes all videos from Mobster's local watch history. This can't be undone.") },
            confirmButton = {
                TextButton(onClick = {
                    WatchHistoryStore.clear(context)
                    entries = emptyList()
                    confirmClear = false
                }) { Text("Clear history") }
            },
            dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancel") } }
        )
    }
}

@Composable
private fun HistoryRow(entry: WatchHistoryEntry, onPlay: () -> Unit, onRemove: () -> Unit, removeLabel: String) {
    var expanded by remember(entry.url) { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
        Surface(
            onClick = onPlay,
            modifier = Modifier.size(width = 124.dp, height = 76.dp).clip(RoundedCornerShape(MobsterCorners.control)),
            color = MaterialTheme.colorScheme.surfaceVariant
        ) {
            if (entry.thumbnail.isNotBlank()) AsyncImage(entry.thumbnail, entry.title, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.History, null, tint = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        Column(Modifier.weight(1f).clickable(onClick = onPlay), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(entry.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(listOf(entry.uploader.ifBlank { entry.platform }, entry.platform).distinct().joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date(entry.watchedAt)),
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Box {
            IconButton(onClick = { expanded = true }) { Icon(Icons.Outlined.MoreVert, "History item options") }
            DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                DropdownMenuItem(text = { Text(removeLabel) },
                    leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null) }, onClick = { expanded = false; onRemove() })
            }
        }
    }
}

private fun historyDayLabel(timestamp: Long): String {
    val now = Calendar.getInstance()
    val date = Calendar.getInstance().apply { timeInMillis = timestamp }
    fun sameDay(a: Calendar, b: Calendar) = a.get(Calendar.YEAR) == b.get(Calendar.YEAR) &&
        a.get(Calendar.DAY_OF_YEAR) == b.get(Calendar.DAY_OF_YEAR)
    if (sameDay(now, date)) return "Today"
    now.add(Calendar.DAY_OF_YEAR, -1)
    if (sameDay(now, date)) return "Yesterday"
    val weekAgo = Calendar.getInstance().apply { add(Calendar.DAY_OF_YEAR, -7) }
    if (date.after(weekAgo)) return "This week"
    return SimpleDateFormat("MMMM yyyy", Locale.getDefault()).format(Date(timestamp))
}
