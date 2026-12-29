package com.inzyhere.universalvideoextractor

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.MusicNote
import androidx.compose.material.icons.outlined.Bookmark
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import com.google.firebase.auth.FirebaseAuth
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

@Composable
internal fun rememberMusicLibraryOwner(): String {
    val native by MobsterSession.accountId.collectAsState()
    val auth = remember { FirebaseAuth.getInstance() }
    var legacy by remember { mutableStateOf(auth.currentUser?.takeUnless { it.isAnonymous }?.uid) }
    DisposableEffect(auth) {
        val listener = FirebaseAuth.AuthStateListener { legacy = it.currentUser?.takeUnless { u -> u.isAnonymous }?.uid }
        auth.addAuthStateListener(listener)
        onDispose { auth.removeAuthStateListener(listener) }
    }
    return native?.let { "native:" + it } ?: legacy?.let { "legacy:" + it } ?: "guest"
}

internal object MobsterSavedMusic {
    data class Feedback(val liked: Boolean = false, val disliked: Boolean = false, val saved: Boolean = false)
    private val revision = MutableStateFlow(0L)
    val changes = revision.asStateFlow()
    private fun prefs(context: Context) = context.getSharedPreferences("mobster_music_library_v1", Context.MODE_PRIVATE)
    fun canStore(url: String): Boolean {
        if (url.length !in 1..2048) return false
        if (MobsterMusicFeedApi.contentId(url) != null) return true
        val uri = Uri.parse(url)
        return uri.scheme == "content" || (uri.scheme in setOf("http", "https") &&
            !uri.host.isNullOrBlank() && uri.userInfo == null &&
            runCatching { uri.queryParameterNames.none { it.lowercase() in setOf("token", "signature", "sig", "key", "access_token", "auth", "x-amz-signature") } }.getOrDefault(false))
    }
    private fun read(context: Context, owner: String): JSONObject =
        runCatching { JSONObject(prefs(context).getString(owner, "{}").orEmpty()) }.getOrElse { JSONObject() }
    private fun state(row: JSONObject?): Feedback = Feedback(row?.optBoolean("liked") == true,
        row?.optBoolean("disliked") == true, row?.optBoolean("saved") == true)
    fun feedback(context: Context, owner: String, url: String): Feedback = state(read(context, owner).optJSONObject(url))
    @Synchronized
    fun toggle(context: Context, owner: String, track: PlayerQueueItem, action: String): Feedback {
        if (!canStore(track.url)) return Feedback()
        val data = read(context, owner)
        val old = state(data.optJSONObject(track.url))
        val next = when (action) {
            "like" -> old.copy(liked = !old.liked, disliked = false)
            "dislike" -> old.copy(disliked = !old.disliked, liked = false)
            "save" -> old.copy(saved = !old.saved)
            else -> return old
        }
        if (!next.saved && !next.liked && !next.disliked) data.remove(track.url)
        else {
            val artwork = track.thumbnail.takeIf { it.startsWith("https://") && canStore(it) }.orEmpty()
            data.put(track.url, JSONObject().put("title", track.title.take(300))
                .put("artist", track.artist.ifBlank { track.uploader }.take(200))
                .put("artwork", artwork).put("platform", track.platform.take(80))
                .put("channelId",track.channelId.take(180)).put("channelUrl",track.channelUrl.take(2048))
                .put("liked", next.liked).put("disliked", next.disliked).put("saved", next.saved)
                .put("updated", System.currentTimeMillis()))
        }
        prefs(context).edit().putString(owner, data.toString()).apply()
        revision.value++
        return next
    }
    fun saved(context: Context, owner: String): List<PlayerQueueItem> {
        val data = read(context, owner)
        return data.keys().asSequence().filter { canStore(it) && state(data.optJSONObject(it)).saved }
            .sortedByDescending { data.optJSONObject(it)?.optLong("updated") ?: 0L }
            .mapNotNull { url -> data.optJSONObject(url)?.let {
                PlayerQueueItem(url = url, title = it.optString("title"), artist = it.optString("artist"),
                    thumbnail = it.optString("artwork"), platform = it.optString("platform"),
                     channelId = it.optString("channelId"),channelUrl = it.optString("channelUrl"))
            } }.toList()
    }
}

@Composable
internal fun MobsterSavedMusicScreen(owner: String, onBack: () -> Unit) {
    val context = LocalContext.current
    val revision by MobsterSavedMusic.changes.collectAsState()
    val rows = remember(owner, revision) { MobsterSavedMusic.saved(context, owner) }
    val scope = rememberCoroutineScope()
    val actualOwner = rememberMusicLibraryOwner()
    var opening by remember(owner) { mutableStateOf(false) }
    var error by remember(owner) { mutableStateOf("") }
    fun open(track: PlayerQueueItem) {
        if (opening || actualOwner != owner) return
        val account = MobsterSession.accountId.value
        scope.launch {
            opening = true
            error = ""
            try {
                val native = MobsterMusicFeedApi.contentId(track.url) != null
                if (native) MobsterMusicFeedApi.page(account, null, "feed")
                if (MobsterSession.accountId.value != account) return@launch
                val intent = Intent(context, MobsterAudioPlayerActivity::class.java)
                    .putExtra(VideoRequest.EXTRA_PLAYER_URL, track.url)
                    .putExtra(VideoRequest.EXTRA_PLAYER_TITLE, track.title)
                    .putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, track.thumbnail)
                    .putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, track.platform)
                     .putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_ID,track.channelId)
                     .putExtra(VideoRequest.EXTRA_PLAYER_CHANNEL_URL,track.channelUrl)
                    .putExtra(MobsterAudioPlayerActivity.EXTRA_ARTIST, track.artist)
                val queue = rows.dropWhile { it.url != track.url }.drop(1)
                if (native) intent.putExtra(MobsterAudioPlayerActivity.EXTRA_FEED_QUEUE, MobsterMusicFeedApi.encodeQueue(queue))
                else if (track.url.startsWith("content:")) {
                    intent.data = Uri.parse(track.url)
                    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    intent.putExtra(MobsterAudioPlayerActivity.EXTRA_LOCAL_QUEUE, JSONArray().apply {
                        queue.filter { it.url.startsWith("content:") }.take(100).forEach {
                            put(JSONObject().put("uri", it.url).put("title", it.title))
                        }
                    }.toString())
                } else intent.putExtra(VideoRequest.EXTRA_PLAYER_QUEUE_JSON,
                    encodePlayerQueue(queue.filter { it.url.startsWith("http") }))
                launchMobsterAudioOrActivity(context, intent)
            } catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (_: Exception) { error = "Could not open this track. Try again." }
            finally { opening = false }
        }
    }
    Column(Modifier.fillMaxSize().padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        MobsterV3SocialHeader("Saved music", onBack)
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
        if (opening) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (rows.isEmpty() && error.isBlank()) MobsterStateMessage("No saved music yet.", scene = MbScene.SAVED)
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            items(rows, key = { it.url }) { track ->
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Row(Modifier.weight(1f).heightIn(min = 56.dp).clickable(enabled = !opening) { open(track) },
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Surface(Modifier.size(44.dp), shape = androidx.compose.foundation.shape.RoundedCornerShape(7.dp),
                            color = MaterialTheme.colorScheme.background) {
                            val coverModel = musicArtworkModel(track.url, track.thumbnail)
                            if (coverModel != null) AsyncImage(coverModel, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                            else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null, tint = MaterialTheme.colorScheme.onBackground) }
                        }
                        Column(Modifier.weight(1f)) {
                            Text(track.title, maxLines = 2, style = MaterialTheme.typography.titleSmall)
                            Text(track.artist, maxLines = 1, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = MaterialTheme.typography.bodySmall)
                        }
                    }
                    IconButton(onClick = {
                        if (actualOwner == owner) {
                            MobsterSavedMusic.toggle(context, owner, track, "save")
                            if (MobsterMusicFeedApi.contentId(track.url) != null) scope.launch {
                                val account = MobsterSession.accountId.value
                                try { MobsterMusicFeedApi.event(track.url, "unsave", owner = account) }
                                catch (e: kotlinx.coroutines.CancellationException) { throw e }
                                catch (_: Exception) { }
                            }
                        }
                    }) {
                        Icon(Icons.Outlined.Bookmark, "Remove saved track", tint = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
    }
}
