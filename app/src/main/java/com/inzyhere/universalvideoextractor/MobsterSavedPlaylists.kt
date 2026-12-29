package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PlaylistPlay
import androidx.compose.material.icons.outlined.MoreVert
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
                                    onChanged: (List<MobsterSavedPlaylist>) -> Unit = {}, modifier: Modifier = Modifier.heightIn(max = 420.dp)) {
    val context = LocalContext.current
    val revision by MobsterSavedPlaylists.changes.collectAsState()
    val rows = remember(owner, revision) { MobsterSavedPlaylists.read(context, owner) }
    if (rows.isEmpty()) Text("No saved playlists yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
    else LazyColumn(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        items(rows, key = { it.url }) { item ->
            var menu by remember(item.url) { mutableStateOf(false) }
            MobsterListRow(Icons.Outlined.PlaylistPlay, item.title.ifBlank { "Saved playlist" },
                subtitle = "Playlist", onClick = { onOpen(item) }, trailing = {
                    Box {
                        IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Playlist options") }
                        DropdownMenu(menu, onDismissRequest = { menu = false }) {
                            DropdownMenuItem(text = { Text("Open playlist") }, onClick = { menu = false; onOpen(item) })
                            DropdownMenuItem(text = { Text("Remove") }, onClick = {
                                menu = false; onChanged(MobsterSavedPlaylists.toggle(context, owner, item))
                            })
                        }
                    }
                })
        }
    }
}

@Composable
internal fun MobsterSavedPlaylistsScreen(owner: String, onBack: () -> Unit) {
    val context = LocalContext.current
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        MobsterV3SocialHeader("Saved playlists", onBack)
        MobsterSavedPlaylistRows(owner, modifier = Modifier.weight(1f), onOpen = { item ->
            context.startActivity(Intent(context, SearchActivity::class.java)
                .putExtra(SearchActivity.EXTRA_ANALYZE_URL, item.url)
                .putExtra(SearchActivity.EXTRA_TITLE, item.title))
        })
    }
}
