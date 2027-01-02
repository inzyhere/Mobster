package com.inzyhere.universalvideoextractor

import android.content.Intent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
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
    val activeOwner by MobsterSession.accountId.collectAsState()
    val changes by MobsterNativeLibrary.changes.collectAsState()
    val syncFailure by MobsterLibraryOutbox.failures.collectAsState()
    val remoteRevision = MobsterRealtimeRevision(owner, "library")
    val latestRemote = rememberUpdatedState(remoteRevision)
    val repository = remember(owner, kind, generation) {
        MobsterLibraryPagingRepository(context, owner, kind, generation, remoteRevision = { latestRemote.value })
    }
    val rows = repository.flow.collectAsLazyPagingItems()
    val state = key(owner, kind, generation) { rememberLazyListState() }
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
                .putExtra("notice_owner", owner))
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
    // A previously composed list must never flash after account/session change.
    if (activeOwner != owner || !repository.current()) return
    val refresh = rows.loadState.refresh
    val append = rows.loadState.append
    val refreshing = refresh is LoadState.Loading
    Column(modifier.fillMaxSize().padding(MobsterSpacing.md),
        verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
        // Keep the restored library header and existing HistoryRow layout.
        if (onBack != null) MobsterBackAction(onBack)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(title, style = MaterialTheme.typography.headlineSmall)
            if (kind == "history" && rows.itemCount > 0)
                TextButton(enabled = !busy && !refreshing, onClick = { confirmClear = true }) { Text("Clear") }
        }
        // Reserve the same progress height to avoid shifting visible rows.
        if (rows.itemCount > 0) Box(Modifier.fillMaxWidth().height(4.dp)) {
            if (refreshing || busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        if (syncFailure != null && repository.current()) {
            Text(syncFailure.orEmpty(), color = MaterialTheme.colorScheme.error)
            TextButton(onClick = MobsterLibraryOutbox::dismissFailure) { Text("Dismiss") }
        }
        val message = failure ?: if (refresh is LoadState.Error) "Could not refresh your library." else null
        if (message != null) {
            Text(message, color = MaterialTheme.colorScheme.error)
            TextButton(enabled = !busy, onClick = { failure = null; rows.refresh() }) { Text("Retry") }
        }
        if (rows.itemCount == 0 && refresh is LoadState.NotLoading && message == null) {
            Text(when (kind) {
                "saved" -> "No saved videos yet."
                "liked" -> "No liked videos yet."
                "disliked" -> "No disliked videos yet."
                else -> "No watch history yet."
            })
        }
        LazyColumn(Modifier.weight(1f), state = state,
            verticalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
            if (rows.itemCount == 0 && refreshing) {
                items(4, key = { "library-loading-$it" }) {
                    LibraryRowSkeleton(first = it == 0)
                }
            }
            items(count = rows.itemCount, key = rows.itemKey { it.entryKey }) { index ->
                val row = rows[index] ?: return@items
                val display = WatchHistoryEntry(row.reference ?: "mobster-cache://library/" + row.entryKey,
                    row.title, row.artwork, row.uploader, row.platform, row.watchedAt)
                HistoryRow(display, onPlay = { play(row) }, onRemove = { remove(row) },
                    removeLabel = "Remove from " + title.lowercase())
            }
            if (append is LoadState.Loading && rows.itemCount > 0) item(key = "library-append-loading") {
                Box(Modifier.fillMaxWidth().padding(12.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(20.dp))
                }
            }
            if (append is LoadState.Error) item(key = "library-append-error") {
                TextButton(onClick = { rows.retry() }) { Text("Retry loading more") }
            }
        }
    }
    if (confirmClear) AlertDialog(onDismissRequest = { confirmClear = false },
        title = { Text("Clear watch history?") },
        text = { Text("This removes your account’s watch history across devices.") },
        confirmButton = { TextButton(onClick = { confirmClear = false; clear() }) { Text("Clear history") } },
        dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancel") } })
}


@Composable
private fun LibraryRowSkeleton(first: Boolean) {
    val colors = MaterialTheme.colorScheme
    val semantics = if (first) Modifier.semantics { contentDescription = "Loading your library" } else Modifier
    Row(semantics.fillMaxWidth().height(76.dp),
        verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(MobsterSpacing.sm)) {
        Box(Modifier.size(width = 124.dp, height = 76.dp)
            .background(colors.surfaceVariant, RoundedCornerShape(MobsterCorners.control)))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Box(Modifier.fillMaxWidth(.88f).height(14.dp).background(colors.surfaceVariant, RoundedCornerShape(5.dp)))
            Box(Modifier.fillMaxWidth(.56f).height(12.dp).background(colors.surfaceVariant, RoundedCornerShape(5.dp)))
            Box(Modifier.fillMaxWidth(.35f).height(10.dp).background(colors.surfaceVariant, RoundedCornerShape(5.dp)))
        }
        Spacer(Modifier.width(48.dp))
    }
}
