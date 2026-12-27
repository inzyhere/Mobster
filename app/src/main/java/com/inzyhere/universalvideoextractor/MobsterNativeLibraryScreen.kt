package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativeLibraryScreen(
    owner: String,
    kind: String,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val changes by MobsterNativeLibrary.changes.collectAsState()
    val remoteRevision=MobsterRealtimeRevision(owner,"library")
    var entries by remember(owner, kind) { mutableStateOf<List<WatchHistoryEntry>>(emptyList()) }
    var cursor by remember(owner, kind) { mutableStateOf<String?>(null) }
    var loading by remember(owner, kind) { mutableStateOf(true) }
    var failure by remember(owner, kind) { mutableStateOf<String?>(null) }
    var retry by remember(owner, kind) { mutableIntStateOf(0) }
    var busy by remember(owner, kind) { mutableStateOf(false) }
    var confirmClear by remember(owner, kind) { mutableStateOf(false) }
    MobsterRealtimeRefresh(owner,remoteRevision,busy || loading) { retry++ }
    val title = when (kind) {
        "saved" -> "Watch later"
        "liked" -> "Liked videos"
        "disliked" -> "Disliked videos"
        else -> "Watch history"
    }

    LaunchedEffect(owner, kind, changes, retry) {
        loading = true
        failure = null
        try {
            val page = MobsterNativeLibrary.page(owner, kind)
            if (MobsterSession.accountId.value == owner) {
                entries = page.entries
                cursor = page.nextCursor
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { if (MobsterSession.accountId.value == owner) failure = "Could not load your library." }
        finally { loading = false }
    }

    fun change(body: JSONObject) {
        if (busy || MobsterSession.accountId.value != owner) return
        busy = true
        scope.launch {
            try {
                MobsterNativeLibrary.change(owner, kind, body)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { failure = "Could not update your library. Try again." }
            finally { busy = false }
        }
    }

    Column(modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
        MobsterV3SocialHeader(if (kind == "history") "History" else title, onBack, trailing = {
            if (kind == "history" && entries.isNotEmpty())
                TextButton(enabled = !busy && !loading, onClick = { confirmClear = true }) { Text("Clear") }
        })
        if (loading || busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        failure?.let {
            MobsterStateMessage("Library unavailable", it, actionLabel = "Retry", onAction = { if (!busy) retry++ })
        }
        if (!loading && failure == null && entries.isEmpty())
            MobsterStateMessage("No videos yet.")
        LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            items(entries, key = { it.url }) { entry ->
                HistoryRow(entry, onPlay = {
                    if (MobsterSession.accountId.value == owner && launchHistoryShortIfKnown(context, entry)) {
                        // A known Short uses the same shared native session as Discover.
                    } else if (MobsterSession.accountId.value == owner && MobsterCommunityMedia.isReference(entry.url)
                        && "/community/media/" in entry.url) {
                        context.startActivity(Intent(context, SharedPostActivity::class.java)
                            .setData(android.net.Uri.parse("mobster://post/" + entry.url.substringAfterLast('/')))
                            .putExtra("notice_owner", owner)
                            .putExtra("play_short_if_known", true))
                    } else if (MobsterSession.accountId.value == owner) launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
                            putExtra(VideoRequest.EXTRA_PLAYER_URL, entry.url)
                            putExtra(VideoRequest.EXTRA_PLAYER_TITLE, entry.title)
                            putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, entry.thumbnail)
                            putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, entry.uploader)
                            putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, entry.platform)
                        })
                }, onRemove = { change(JSONObject().put("action", "remove").put("url", entry.url)) },
                    removeLabel = "Remove from " + title.lowercase())
            }
            if (cursor != null) item {
                TextButton(enabled = !loading && !busy, onClick = {
                    val next = cursor ?: return@TextButton
                    busy = true
                    val observedRevision = changes
                    scope.launch {
                        try {
                            val page = MobsterNativeLibrary.page(owner, kind, next)
                            if (MobsterSession.accountId.value == owner &&
                                MobsterNativeLibrary.changes.value == observedRevision) {
                                entries = (entries + page.entries).distinctBy { it.url }
                                cursor = page.nextCursor
                            }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (_: Exception) { failure = "Could not load more videos." }
                        finally { busy = false }
                    }
                }) { Text("Load more") }
            }
        }
    }
    if (confirmClear) AlertDialog(
        onDismissRequest = { confirmClear = false },
        title = { Text("Clear watch history?") },
        text = { Text("This removes your account’s watch history across devices.") },
        confirmButton = { TextButton(onClick = {
            confirmClear = false
            change(JSONObject().put("action", "clear"))
        }) { Text("Clear history") } },
        dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancel") } }
    )
}
