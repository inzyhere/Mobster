package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import org.json.JSONArray
import org.json.JSONObject
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

internal data class MobsterSavedPlaylist(val url: String, val title: String, val thumbnail: String)

internal object MobsterSavedPlaylists {
    private val revision = MutableStateFlow(0L)
    val changes = revision.asStateFlow()
    private fun prefs(context: Context) = context.getSharedPreferences("mobster_saved_video_playlists", Context.MODE_PRIVATE)
    private fun valid(url: String): Boolean {
        val uri = Uri.parse(url)
        return uri.scheme == "https" && !uri.host.isNullOrBlank() && uri.userInfo == null &&
            (uri.port == -1 || uri.port == 443) && url.length <= 2048 && isProbablePlaylistUrl(url)
    }

    fun read(context: Context, owner: String): List<MobsterSavedPlaylist> {
        val rows = runCatching { JSONArray(prefs(context).getString(owner, "[]")) }.getOrElse { JSONArray() }
        return buildList {
            for (i in 0 until minOf(rows.length(), 200)) {
                val row = rows.optJSONObject(i) ?: continue
                val url = row.optString("url")
                if (valid(url)) add(MobsterSavedPlaylist(url, row.optString("title"), row.optString("thumbnail")))
            }
        }.distinctBy { it.url }
    }

    @Synchronized
    fun toggle(context: Context, owner: String, item: MobsterSavedPlaylist): List<MobsterSavedPlaylist> {
        if (!valid(item.url)) return read(context, owner)
        val old = read(context, owner)
        val rows = if (old.any { it.url == item.url }) old.filterNot { it.url == item.url }
            else (listOf(item) + old).take(200)
        val data = JSONArray()
        rows.forEach {
            data.put(JSONObject().put("url", it.url).put("title", it.title.take(300))
                .put("thumbnail", it.thumbnail.take(2048)))
        }
        prefs(context).edit().putString(owner, data.toString()).apply()
        revision.value += 1
        return rows
    }
}

@Composable
internal fun MobsterSavedPlaylistRows(owner: String, onOpen: (MobsterSavedPlaylist) -> Unit,
                                    onChanged: (List<MobsterSavedPlaylist>) -> Unit = {}) {
    val context = LocalContext.current
    val revision by MobsterSavedPlaylists.changes.collectAsState()
    val rows = remember(owner, revision) { MobsterSavedPlaylists.read(context, owner) }
    if (rows.isEmpty()) Text("No saved playlists yet.")
    else LazyColumn(Modifier.fillMaxWidth().heightIn(max = 420.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items(rows, key = { it.url }) { item ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Row(Modifier.weight(1f).clickable { onOpen(item) }.padding(vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    AsyncImage(item.thumbnail.ifBlank { null }, null, Modifier.size(width = 88.dp, height = 54.dp), contentScale = ContentScale.Crop)
                    Text(item.title, style = MaterialTheme.typography.titleSmall, maxLines = 2)
                }
                TextButton(onClick = {
                    onChanged(MobsterSavedPlaylists.toggle(context, owner, item))
                }) { Text("Remove") }
            }
        }
    }
}

@Composable
internal fun MobsterSavedPlaylistsScreen(owner: String, onBack: () -> Unit) {
    val context = LocalContext.current
    Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        TextButton(onClick = onBack) { Text("Back") }
        Text("Saved playlists", style = MaterialTheme.typography.headlineSmall)
        MobsterSavedPlaylistRows(owner, onOpen = { item ->
            context.startActivity(Intent(context, SearchActivity::class.java)
                .putExtra(SearchActivity.EXTRA_ANALYZE_URL, item.url)
                .putExtra(SearchActivity.EXTRA_TITLE, item.title))
        })
    }
}
