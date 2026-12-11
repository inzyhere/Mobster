package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

internal fun isMobsterAudio(item: SavedMediaItem): Boolean =
    item.mimeType?.startsWith("audio/", true) == true ||
        item.name.substringAfterLast('.', "").lowercase() in setOf("mp3", "m4a", "aac", "ogg", "opus", "wav", "flac")

internal fun mobsterLocalAudioIntent(context: Context, item: SavedMediaItem,
                                    queue: List<SavedMediaItem> = emptyList()): Intent =
    Intent(context, MobsterAudioPlayerActivity::class.java)
        .setData(item.uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        .putExtra(VideoPlayerActivity.EXTRA_PLAYER_TITLE, item.name.substringBeforeLast('.'))
        .putExtra(MobsterAudioPlayerActivity.EXTRA_LOCAL_QUEUE, JSONArray().apply {
            queue.filter { isMobsterAudio(it) && it.uri != item.uri }.take(100).forEach {
                put(JSONObject().put("uri", it.uri.toString()).put("title", it.name.substringBeforeLast('.')))
            }
        }.toString())

@Composable
internal fun MobsterMusicLibrary(onDownloads: () -> Unit) {
    val context = LocalContext.current
    var tracks by remember { mutableStateOf<List<SavedMediaItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    LaunchedEffect(context) {
        while (true) {
            tracks = withContext(Dispatchers.IO) { loadMobsterSavedMedia(context, audioOnly = true).filter(::isMobsterAudio) }
            loading = false
            delay(5000)
        }
    }
    fun search() {
        context.startActivity(Intent(context, DiscoverySearchActivity::class.java)
            .putExtra(DiscoverySearchActivity.EXTRA_INITIAL_TAB, "Music"))
    }
    fun play(index: Int, list: List<SavedMediaItem> = tracks) {
        val track = list.getOrNull(index) ?: return
        context.startActivity(mobsterLocalAudioIntent(context, track, list.drop(index + 1)))
    }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 100.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("Mobster Music", Modifier.weight(1f), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                IconButton(onClick = ::search) { Icon(Icons.Outlined.Search, "Search music") }
                IconButton(onClick = onDownloads) { Icon(Icons.Outlined.Download, "Downloads") }
            }
            Surface(onClick = ::search, modifier = Modifier.fillMaxWidth(), shape = RoundedCornerShape(24.dp),
                color = MaterialTheme.colorScheme.surfaceVariant) {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Icon(Icons.Outlined.Search, null)
                    Text("Search music")
                }
            }
        }
        item {
            Row(Modifier.fillMaxWidth().padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Downloaded music", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                if (tracks.isNotEmpty()) Text(tracks.size.toString(), color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (tracks.isNotEmpty()) Row(Modifier.fillMaxWidth().padding(top = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(onClick = { play(0) }, modifier = Modifier.weight(1f)) { Text("Play all") }
                OutlinedButton(onClick = { play(0, tracks.shuffled()) }, modifier = Modifier.weight(1f)) { Text("Shuffle") }
            }
            if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            else if (tracks.isEmpty()) {
                Text("No downloaded tracks", Modifier.padding(vertical = 12.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                TextButton(onClick = ::search) { Text("Find music") }
            }
        }
        itemsIndexed(tracks, key = { _, item -> item.uri.toString() }) { index, item ->
            Row(Modifier.fillMaxWidth().clickable { play(index) }.padding(vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Surface(Modifier.size(54.dp), shape = RoundedCornerShape(8.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                    Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null) }
                }
                Column(Modifier.weight(1f)) {
                    Text(item.name.substringBeforeLast('.'), style = MaterialTheme.typography.titleSmall,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(item.name.substringAfterLast('.', "").uppercase(), style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                IconButton(onClick = { play(index) }) { Icon(Icons.Filled.PlayArrow, "Play track") }
            }
        }
    }
}
