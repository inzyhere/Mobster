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
    val generation by MobsterSession.sessionGeneration.collectAsState()
    val stamp = remember(owner, generation) { MobsterSurfaceMemoryCache.Scope(owner, generation) }
    val cache = MobsterWarmSurfaceCache.memory
    val route = "library:$kind"
    fun current() = MobsterSession.accountId.value == owner && MobsterSession.sessionGeneration.value == stamp.generation
    fun invalidate() { if (current()) cache.invalidate(stamp, route) }
    val changes by MobsterNativeLibrary.changes.collectAsState()
    val remoteRevision=MobsterRealtimeRevision(owner,"library")
    fun MobsterLibrarySnapshot.Page.entries() = rows.map {
        WatchHistoryEntry(it.url, it.title, it.thumbnail, it.uploader, it.platform, it.watchedAt)
    }
    val initial = remember(stamp, kind) { if (current()) cache.read(stamp, route, changes) else null }
    val restored = remember(stamp, kind) { initial?.payload?.let(MobsterLibrarySnapshot::decode) }
    var entries by remember(stamp, kind) { mutableStateOf(restored?.entries().orEmpty()) }
    var cursor by remember(stamp, kind) { mutableStateOf(restored?.cursor) }
    var loading by remember(stamp, kind) { mutableStateOf(restored == null) }
    var failure by remember(stamp, kind) { mutableStateOf<String?>(null) }
    var retry by remember(stamp, kind) { mutableIntStateOf(0) }
    var busy by remember(stamp, kind) { mutableStateOf(false) }
    var confirmClear by remember(stamp, kind) { mutableStateOf(false) }
    key(stamp, kind) { MobsterRealtimeRefresh(owner,remoteRevision,busy || loading,initialApplied = remoteRevision) { retry++ } }
    val title = when (kind) {
        "saved" -> "Watch later"
        "liked" -> "Liked videos"
        "disliked" -> "Disliked videos"
        else -> "Watch history"
    }

    fun save(ticket: MobsterSurfaceMemoryCache.Ticket, localRevision: Long, remote: Long, refresh: Boolean) {
        if (!current() || MobsterNativeLibrary.changes.value != localRevision) return
        val cachedRemote = if (refresh) remote else cache.read(stamp, route, localRevision)
            ?.payload?.let(MobsterLibrarySnapshot::decode)?.remoteRevision ?: return
        val payload = MobsterLibrarySnapshot.encode(entries.map {
            MobsterLibrarySnapshot.Row(it.url, it.title, it.thumbnail, it.uploader, it.platform, it.watchedAt)
        }, cursor, cachedRemote, { MobsterFeedRestore.publicPage(it) || MobsterCommunityMedia.isReference(it) },
            MobsterFeedRestore::publicArtwork)
        if (payload == null) invalidate() else cache.put(ticket, route, localRevision, payload, refresh)
    }

    LaunchedEffect(stamp, kind, changes, retry) {
        if (!current()) return@LaunchedEffect
        val cached = cache.read(stamp, route, changes)
        val pageFromCache = cached?.payload?.let(MobsterLibrarySnapshot::decode)
        if (retry == 0 && cached?.fresh == true && pageFromCache != null &&
            pageFromCache.remoteRevision == remoteRevision && !pageFromCache.artworkIncomplete) {
            entries = pageFromCache.entries(); cursor = pageFromCache.cursor; loading = false; failure = null
            return@LaunchedEffect
        }
        loading = true
        failure = null
        val observed = changes
        val remote = remoteRevision
        val ticket = cache.ticket(stamp)
        try {
            val page = MobsterNativeLibrary.page(owner, kind)
            if (current() && MobsterNativeLibrary.changes.value == observed) {
                entries = page.entries
                cursor = page.nextCursor
                save(ticket, observed, remote, refresh = true)
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failureResponse: AccountError) {
            if (current()) {
                if (failureResponse.status in setOf(401, 403, 404)) { invalidate(); entries = emptyList(); cursor = null }
                failure = "Could not load your library."
            }
        }
        catch (_: Exception) { if (current()) failure = "Could not load your library." }
        finally { loading = false }
    }

    fun change(body: JSONObject) {
        if (busy || !current()) return
        invalidate()
        busy = true
        scope.launch {
            try {
                if (current()) MobsterNativeLibrary.change(owner, kind, body)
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
        if ((loading || busy) && entries.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
        failure?.let {
            MobsterStateMessage("Library unavailable", it, actionLabel = "Retry", onAction = { if (!busy) retry++ })
        }
        if (!loading && failure == null && entries.isEmpty())
            MobsterStateMessage("No videos yet.")
        LazyColumn(Modifier.weight(1f), contentPadding = PaddingValues(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(MobsterSpacing.xs)) {
            items(entries, key = { it.url }) { entry ->
                HistoryRow(entry, onPlay = {
                    if (current() && launchHistoryShortIfKnown(context, entry)) {
                        // A known Short uses the same shared native session as Discover.
                    } else if (current() && MobsterCommunityMedia.isReference(entry.url)
                        && "/community/media/" in entry.url) {
                        context.startActivity(Intent(context, SharedPostActivity::class.java)
                            .setData(android.net.Uri.parse("mobster://post/" + entry.url.substringAfterLast('/')))
                            .putExtra("notice_owner", owner))
                    } else if (current()) launchMobsterAudioOrActivity(context, Intent(VideoRequest.ACTION).apply {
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
                    if (!current()) return@TextButton
                    busy = true
                    val observedRevision = changes
                    val observedRemote = remoteRevision
                    val ticket = cache.ticket(stamp)
                    scope.launch {
                        try {
                            val page = MobsterNativeLibrary.page(owner, kind, next)
                            if (current() && MobsterNativeLibrary.changes.value == observedRevision) {
                                entries = (entries + page.entries).distinctBy { it.url }
                                cursor = page.nextCursor
                                save(ticket, observedRevision, observedRemote, refresh = false)
                            }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (blocked: AccountError) {
                            if (current() && blocked.status in setOf(401, 403, 404)) {
                                invalidate(); entries = emptyList(); cursor = null
                            }
                            failure = "Could not load more videos."
                        }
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
