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
import androidx.compose.runtime.saveable.rememberSaveable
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
import com.google.firebase.auth.FirebaseAuth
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
    /** Native sessions use the Mobster API; legacy sessions retain their existing store. */
    fun all(context: Context): List<WatchHistoryEntry> = MobsterCloudInteractions.historyEntries()

    fun record(context: Context, entry: WatchHistoryEntry) {
        MobsterCloudInteractions.recordHistory(context, entry)
    }

    fun remove(context: Context, url: String) {
        MobsterCloudInteractions.removeHistory(context, url)
    }

    fun clear(context: Context) {
        MobsterCloudInteractions.clearHistory(context)
    }
}

@Composable
fun WatchHistoryScreen(modifier: Modifier = Modifier, onBack: (() -> Unit)? = null) {
    val nativeOwner by MobsterSession.accountId.collectAsState()
    nativeOwner?.let { id ->
        key(id) { MobsterNativeLibraryScreen(id, "history", modifier = modifier, onBack = onBack) }
        return
    }
    val context = LocalContext.current
    val auth = remember { FirebaseAuth.getInstance() }
    var signedIn by remember { mutableStateOf(auth.currentUser?.takeUnless { it.isAnonymous } != null) }
    DisposableEffect(auth) {
        val listener = FirebaseAuth.AuthStateListener { signedIn = it.currentUser?.takeUnless { user -> user.isAnonymous } != null }
        auth.addAuthStateListener(listener)
        onDispose { auth.removeAuthStateListener(listener) }
    }
    val entries by MobsterCloudInteractions.historyFlow.collectAsState()
    var query by rememberSaveable { mutableStateOf("") }
    var showFilter by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    var confirmClear by remember { mutableStateOf(false) }
    val filtered = entries.filter {
        query.isBlank() || it.title.contains(query, true) || it.uploader.contains(query, true) || it.platform.contains(query, true)
    }
    Column(modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md)) {
        Row(Modifier.fillMaxWidth().padding(top = MobsterSpacing.lg, bottom = MobsterSpacing.xs).heightIn(min = MobsterTouchTarget.minimum), verticalAlignment = Alignment.CenterVertically) {
            if (onBack != null) MobsterBackAction(onBack)
            Text("History", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            if (entries.isNotEmpty()) {
                Box {
                    IconButton(onClick = { menu = true }) {
                        Icon(Icons.Outlined.MoreVert, contentDescription = "History options")
                    }
                    DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                        DropdownMenuItem(text = { Text(if (showFilter) "Close history filter" else "Filter history") },
                            leadingIcon = { Icon(Icons.Outlined.Search, null) }, onClick = {
                                showFilter = !showFilter; if (!showFilter) query = ""; menu = false
                            })
                        DropdownMenuItem(text = { Text("Clear all watch history") },
                            leadingIcon = { Icon(Icons.Outlined.DeleteOutline, null) },
                            onClick = { confirmClear = true; menu = false })
                    }
                }
            }
        }
        if (signedIn && entries.isNotEmpty() && showFilter) {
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
        }
        if (!signedIn) {
            Box(Modifier.fillMaxSize().padding(MobsterSpacing.xl), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
                    Icon(Icons.Outlined.History, null, modifier = Modifier.size(42.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("Sign in to sync your activity", style = MaterialTheme.typography.titleMedium)
                    Text("Private · Synced across devices",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = {
                        context.startActivity(Intent(context, MobsterAuthenticationActivity::class.java))
                    }) { Text("Sign in or create account") }
                }
            }
        } else if (filtered.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(MobsterSpacing.xl), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
                    Icon(Icons.Outlined.History, null, modifier = Modifier.size(42.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(if (entries.isEmpty()) "Your watch history is empty" else "No matching videos", style = MaterialTheme.typography.titleMedium)
                    Text(if (entries.isEmpty()) "Videos you watch in Mobster will appear here." else "Try another title or creator.",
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
                                launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
                                    putExtra(VideoRequest.EXTRA_PLAYER_URL, entry.url)
                                    putExtra(VideoRequest.EXTRA_PLAYER_TITLE, entry.title)
                                    putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, entry.thumbnail)
                                    putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, entry.uploader)
                                    putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, entry.platform)
                                })
                            },
                            onRemove = { WatchHistoryStore.remove(context, entry.url) },
                            removeLabel = "Remove from watch history"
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
            text = { Text("This removes your Mobster watch history from your account. This can't be undone.") },
            confirmButton = {
                TextButton(onClick = {
                    WatchHistoryStore.clear(context)
                    confirmClear = false
                }) { Text("Clear history") }
            },
            dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancel") } }
        )
    }
}

@Composable
internal fun HistoryRow(entry: WatchHistoryEntry, onPlay: () -> Unit, onRemove: () -> Unit, removeLabel: String) {
    var expanded by remember(entry.url) { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
        Surface(
            onClick = onPlay,
            modifier = Modifier.size(width = 106.dp, height = 60.dp).clip(RoundedCornerShape(8.dp)),
            color = MaterialTheme.colorScheme.surfaceVariant
        ) {
            val nativeFrame = if (MobsterCommunityMedia.isReference(entry.url)) nativePoster(entry.url) else null
            if (nativeFrame != null) AsyncImage(nativeFrame, entry.title, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            else if (entry.thumbnail.isNotBlank()) AsyncImage(entry.thumbnail, entry.title, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.History, null, tint = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        Column(Modifier.weight(1f).heightIn(min = 60.dp).clickable(onClick = onPlay),
            verticalArrangement = Arrangement.Center) {
            Text(entry.title, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium,
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            val metadata = listOf(entry.uploader.ifBlank { entry.platform },
                SimpleDateFormat("h:mm a", Locale.getDefault()).format(Date(entry.watchedAt)))
                .filter { it.isNotBlank() }.joinToString(" · ")
            Text(metadata, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)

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
