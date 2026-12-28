package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.paging.LoadState
import androidx.paging.compose.collectAsLazyPagingItems
import androidx.paging.compose.itemKey
import com.inzyhere.universalvideoextractor.data.local.CachedLibraryRow
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MobsterNativeLibraryScreen(
    owner: String, kind: String, modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val changes by MobsterNativeLibrary.changes.collectAsState()
    val syncFailure by MobsterLibraryOutbox.failures.collectAsState()
    val remoteRevision = MobsterRealtimeRevision(owner, "library")
    val latestRemote = rememberUpdatedState(remoteRevision)
    val repository = remember(owner, kind, generation) {
        MobsterLibraryPagingRepository(context, owner, kind, generation, remoteRevision = { latestRemote.value })
    }
    val rows = repository.flow.collectAsLazyPagingItems()
    val state = rememberLazyListState()
    var busy by remember(repository) { mutableStateOf(false) }
    var failure by remember(repository) { mutableStateOf<String?>(null) }
    var confirmClear by remember(repository) { mutableStateOf(false) }
    var appliedChanges by remember(repository) { mutableLongStateOf(changes) }
    var appliedRemote by remember(repository) { mutableLongStateOf(remoteRevision) }
    LaunchedEffect(repository, changes, remoteRevision, busy) {
        if (!busy && repository.current() && (changes != appliedChanges || remoteRevision != appliedRemote)) {
            appliedChanges = changes; appliedRemote = remoteRevision
            rows.refresh()
        }
    }
    val title = when (kind) {
        "saved" -> "Watch later"
        "liked" -> "Liked videos"
        "disliked" -> "Disliked videos"
        else -> "Watch history"
    }
    fun run(action: suspend () -> Unit) {
        if (busy || !repository.current()) return
        busy = true; failure = null
        scope.launch {
            try { if (repository.current()) action() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { if (repository.current()) failure = "Could not update or open the item. Try again." }
            finally { busy = false }
        }
    }
    fun play(row: CachedLibraryRow) = run {
        val entry = repository.resolve(row)
        if (entry == null) { repository.removeLocal(row.entryKey); rows.refresh(); return@run }
        if (!repository.current()) return@run
        if (launchHistoryShortIfKnown(context, entry)) {
            // Known Shorts still use the shared native session.
        } else if (MobsterCommunityMedia.isReference(entry.url) && "/community/media/" in entry.url) {
            context.startActivity(Intent(context, SharedPostActivity::class.java)
                .setData(android.net.Uri.parse("mobster://post/" + entry.url.substringAfterLast('/')))
                .putExtra("notice_owner", owner)
                .putExtra("play_short_if_known", true))
        } else launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
            putExtra(VideoRequest.EXTRA_PLAYER_URL, entry.url)
            putExtra(VideoRequest.EXTRA_PLAYER_TITLE, entry.title)
            putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL, entry.thumbnail)
            putExtra(VideoRequest.EXTRA_PLAYER_UPLOADER, entry.uploader)
            putExtra(VideoRequest.EXTRA_PLAYER_PLATFORM, entry.platform)
        })
    }
    fun remove(row: CachedLibraryRow) = run {
        val entry = repository.resolve(row)
        if (!repository.current()) return@run
        if (entry != null) MobsterNativeLibrary.change(owner, kind, JSONObject().put("action", "remove").put("url", entry.url))
        if (repository.current()) { repository.removeLocal(row.entryKey); rows.refresh() }
    }
    fun clear() = run {
        MobsterNativeLibrary.change(owner, kind, JSONObject().put("action","clear"))
        if (repository.current()) { repository.removeLocal(null); rows.refresh() }
    }
    val refresh = rows.loadState.refresh
    val append = rows.loadState.append
    Column(modifier.fillMaxSize().padding(horizontal = MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
        MobsterV3SocialHeader(if (kind == "history") "History" else title, onBack, trailing = {
            if (kind == "history" && rows.itemCount > 0)
                TextButton(enabled = !busy, onClick = { confirmClear = true }) { Text("Clear") }
        })
        if (syncFailure != null && repository.current()) MobsterStateMessage("Library sync", syncFailure.orEmpty(),
            actionLabel = "Dismiss", onAction = MobsterLibraryOutbox::dismissFailure)
        val message = failure ?: if (refresh is LoadState.Error) "Could not refresh your library." else null
        if (message != null) MobsterStateMessage("Library unavailable", message, actionLabel = "Retry", onAction = { if (!busy) rows.refresh() })
        if (rows.itemCount == 0 && refresh is LoadState.Loading)
            Box(Modifier.fillMaxWidth().padding(24.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(Modifier.size(24.dp)) }
        if (rows.itemCount == 0 && refresh is LoadState.NotLoading && message == null)
            MobsterStateMessage("No videos yet.")
        LazyColumn(Modifier.weight(1f), state = state, contentPadding = PaddingValues(bottom = 16.dp),
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            items(count = rows.itemCount, key = rows.itemKey { it.entryKey }) { index ->
                val row = rows[index] ?: return@items
                // Only a verified canonical reference is used as a poster source; otherwise show safe cached artwork.
                val display = WatchHistoryEntry(row.reference ?: "mobster-cache://library/" + row.entryKey,
                    row.title, row.artwork, row.uploader, row.platform, row.watchedAt)
                HistoryRow(display, onPlay = { play(row) }, onRemove = { remove(row) },
                    removeLabel = "Remove from " + title.lowercase())
            }
            if (append is LoadState.Loading && rows.itemCount > 0) item {
                Box(Modifier.fillMaxWidth().padding(12.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(Modifier.size(20.dp)) }
            }
            if (append is LoadState.Error) item { TextButton(onClick = { rows.retry() }) { Text("Retry") } }
        }
    }
    if (confirmClear) AlertDialog(onDismissRequest = { confirmClear = false },
        title = { Text("Clear watch history?") },
        text = { Text("This removes your account’s watch history across devices.") },
        confirmButton = { TextButton(onClick = { confirmClear = false; clear() }) { Text("Clear history") } },
        dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancel") } })
}
