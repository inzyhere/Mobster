package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.net.Uri
import android.os.SystemClock
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray

/** Native and external records never share a resolver or a queue identity. */
private sealed interface CombinedRow {
    val key: String
    val title: String
    val creator: String
    data class Native(val track: PlayerQueueItem): CombinedRow {
        override val key get() = track.url
        override val title get() = track.title
        override val creator get() = track.artist
    }
    data class External(val id: String, override val title: String,
                        override val creator: String, val label: String,
                        val sourcePage: String): CombinedRow {
        override val key get() = "source:" + id
    }
}

private data class ExternalLaneState(
    val lane: MobsterProviderFeedApi.Lane,
    val status: String = "ready",
    val retryAt: Long = 0L,
    val emptyPages: Int = 0
) {
    val ready get() = status == "ready"
    val failed get() = status in setOf("busy","rate_limited","unavailable","deadline","transport")
}

private fun externalRow(source: MobsterProviderFeedApi.Source, row: org.json.JSONObject): CombinedRow.External? =
    if (source == MobsterProviderFeedApi.Source.OPEN_MUSIC) {
        MobsterMusicFeedApi.parseOpenRows(JSONArray().put(row)).firstOrNull()?.let {
            CombinedRow.External(it.id,it.title,it.creator,"Openverse · " + it.license,it.sourcePage)
        }
    } else {
        MobsterOpenVideoApi.parse(row,source)?.let {
            val label = if (it.liveState == "none") "PeerTube · Video" else "PeerTube · " + it.liveState + " (unverified)"
            CombinedRow.External(it.id,it.title,it.creator,label,it.sourcePage)
        }
    }

/** Explicit query discovery; no extra upstream requests during ordinary Home scrolling. */
@Composable
internal fun MobsterCombinedDiscoveryResults(owner: String?, query: String, modifier: Modifier,
                                             onRefresh: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val list = rememberLazyListState()
    var rows by remember { mutableStateOf<List<CombinedRow>>(emptyList()) }
    var external by remember { mutableStateOf(MobsterProviderFeedApi.Source.entries.map {
        ExternalLaneState(MobsterProviderFeedApi.Lane(it,query))
    }) }
    var externalBusy by remember { mutableStateOf(false) }
    var batchUnavailable by remember { mutableStateOf(false) }
    var externalRevision by remember { mutableIntStateOf(0) }
    var nativeCursor by remember { mutableStateOf<String?>(null) }
    var nativeInitial by remember { mutableStateOf(false) }
    var nativeBusy by remember { mutableStateOf(false) }
    var nativeFailure by remember { mutableStateOf(false) }
    var nativeRestart by remember { mutableStateOf(false) }
    var nativeEmpty by remember { mutableIntStateOf(0) }
    var nativeRevision by remember { mutableIntStateOf(0) }
    var initialJointComplete by remember { mutableStateOf(false) }
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _,_ -> resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED) }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    val currentOwner by MobsterSession.accountId.collectAsState()
    if (currentOwner != owner) return

    // One shared append-only visible list. Independent lane calls never reorder
    // an existing row under the user's finger; server order is kept per batch.
    fun append(incoming: List<CombinedRow>) {
        rows = MobsterFeedIdentity.merge(rows,incoming) { it.key }
    }

    suspend fun loadNative(cursor: String?) {
        nativeBusy = true
        nativeFailure = false
        try {
            val page = MobsterMusicFeedApi.page(owner,cursor,"search:" + query)
            if (MobsterSession.accountId.value != owner) return
            val before = rows.size
            append(page.tracks.map { CombinedRow.Native(it) })
            nativeEmpty = MobsterFeedIdentity.noGrowth(before,rows.size,nativeEmpty)
            nativeCursor = page.cursor?.takeUnless { it == cursor }
            nativeInitial = true
            if (nativeEmpty >= 3 && nativeCursor != null) {
                nativeFailure = true
                nativeRestart = true
            }
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) {
            nativeFailure = true
            nativeRestart = e.status in setOf(400,401)
        } catch (_: Exception) { nativeFailure = true }
        finally { nativeBusy = false }
    }

    suspend fun loadExternal(selected: List<ExternalLaneState>, joint: Boolean = false) {
        if (selected.isEmpty()) return
        externalBusy = true
        if (joint) nativeBusy = true
        try {
            val jointPage = if (joint) MobsterMusicFeedApi.jointFirstPage(owner,query,selected.map { it.lane }) else null
            val page = jointPage?.providers ?: MobsterProviderFeedApi.combined(owner,selected.map { it.lane })
            if (MobsterSession.accountId.value != owner) return
            val oldKeys = rows.mapTo(HashSet()) { it.key }
            val incoming = page.orderedRows.mapNotNull { (source,row) -> externalRow(source,row) }
            val native = jointPage?.native
            if (native != null) {
                val nativeRows = native.tracks.map { CombinedRow.Native(it) }
                val pool = (nativeRows + incoming).associateBy { it.key }
                val order = page.jointOrder
                val ranked = if (order == null) emptyList() else (0 until order.length()).mapNotNull { i ->
                    val ref = order.optJSONObject(i) ?: return@mapNotNull null
                    val key = when(ref.optString("kind")) {
                        "native" -> "mobster-audio:" + ref.optString("id")
                        "external" -> "source:" + ref.optString("id")
                        else -> return@mapNotNull null
                    }
                    pool[key]
                }
                append((ranked + pool.values).distinctBy { it.key })
                nativeCursor = native.cursor
                nativeInitial = true
                nativeFailure = false
            } else append(incoming)
            val outcomes = page.lanes.associateBy { it.lane.source }
            val tick = SystemClock.elapsedRealtime()
            external = external.map { state ->
                val result = outcomes[state.lane.source] ?: return@map state
                when {
                    result.status == "ok" -> {
                        val accepted = incoming.count { item ->
                            item.key !in oldKeys && item.id.startsWith(state.lane.source.provider + ":") &&
                                (0 until result.rows.length()).any { i -> result.rows.getJSONObject(i).optString("id") == item.id }
                        }
                        val empty = if (accepted > 0) 0 else state.emptyPages + 1
                        state.copy(lane=state.lane.copy(continuation=result.next),
                            status=if (result.next == null) "done" else if (empty >= 3) "refresh" else "ready",
                            emptyPages=empty)
                    }
                    result.retryable -> state.copy(status=result.status,
                        retryAt=tick + (result.retryAfterSeconds ?: 15) * 1000L)
                    else -> state.copy(status="refresh")
                }
            }
            now = tick
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) {
            if (MobsterProviderFeedApi.fallbackAllowed(e)) batchUnavailable = true
            val selectedSources = selected.map { it.lane.source }.toSet()
            val tick = SystemClock.elapsedRealtime()
            external = external.map { if (it.lane.source in selectedSources)
                it.copy(status=if (batchUnavailable || e.status in setOf(400,401)) "refresh" else "transport",
                    retryAt=tick + 60_000L) else it }
            now = tick
        } catch (_: Exception) {
            val selectedSources = selected.map { it.lane.source }.toSet()
            val tick = SystemClock.elapsedRealtime()
            external = external.map { if (it.lane.source in selectedSources)
                it.copy(status="transport",retryAt=tick + 15_000L) else it }
            now = tick
        } finally {
            externalBusy = false
            if (joint) nativeBusy = false
        }
    }

    LaunchedEffect(resumed) {
        if (resumed && !initialJointComplete && !externalBusy) {
            loadExternal(external,joint=true)
            initialJointComplete = true
            // An older or disabled batch backend must not hide native Music.
            if (!nativeInitial && !nativeBusy && !nativeFailure) loadNative(null)
        }
    }
    val cooling = external.any { it.failed && it.retryAt > now }
    LaunchedEffect(cooling,resumed) {
        if (cooling && resumed) while (external.any { it.failed && it.retryAt > now }) {
            delay(1000)
            now = SystemClock.elapsedRealtime()
        }
    }
    MobsterAutomaticTail(list,nativeRevision,MobsterFeedLookahead.MUSIC,candidate={
        if (resumed && nativeInitial && !nativeBusy && !nativeFailure && rows.size < 400) nativeCursor else null
    }) { loadNative(it) }
    MobsterAutomaticTail(list,externalRevision,1,candidate={
        if (resumed && !externalBusy && !batchUnavailable && rows.size < 400)
            external.filter { it.ready && it.lane.continuation != null }.takeIf { it.isNotEmpty() }
        else null
    }) { loadExternal(it) }

    fun openSource(url: String) {
        try { context.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(url))) }
        catch (_: android.content.ActivityNotFoundException) {
            Toast.makeText(context,"No browser available",Toast.LENGTH_SHORT).show()
        }
    }
    fun play(track: PlayerQueueItem) {
        if (MobsterSession.accountId.value != owner || nativeBusy || MobsterMusicFeedApi.contentId(track.url) == null) return
        val queue = rows.filterIsInstance<CombinedRow.Native>().map { it.track }
        val index = queue.indexOfFirst { it.url == track.url }
        if (index < 0) return
        context.startActivity(Intent(context,MobsterAudioPlayerActivity::class.java)
            .putExtra(VideoRequest.EXTRA_PLAYER_URL,track.url)
            .putExtra(VideoRequest.EXTRA_PLAYER_TITLE,track.title)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_ARTIST,track.artist)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_CREATOR_ID,track.channelId)
            .putExtra(VideoRequest.EXTRA_PLAYER_THUMBNAIL,track.thumbnail)
            .putExtra(MobsterAudioPlayerActivity.EXTRA_FEED_QUEUE,MobsterMusicFeedApi.encodeQueue(queue.drop(index+1))))
    }
    LazyColumn(modifier.fillMaxWidth(),state=list,verticalArrangement=Arrangement.spacedBy(8.dp)) {
        items(rows,key={ it.key }) { row ->
            Row(Modifier.fillMaxWidth().clickable {
                when (row) {
                    is CombinedRow.Native -> play(row.track)
                    is CombinedRow.External -> openSource(row.sourcePage)
                }
            }.padding(vertical=10.dp),verticalAlignment=Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(row.title,maxLines=2,overflow=TextOverflow.Ellipsis,style=MaterialTheme.typography.titleMedium)
                    if (row.creator.isNotBlank()) Text(row.creator,maxLines=1,overflow=TextOverflow.Ellipsis)
                    Text(when(row) {
                        is CombinedRow.Native -> "Mobster · Music"
                        is CombinedRow.External -> row.label + " · Original source"
                    },style=MaterialTheme.typography.labelSmall,color=MaterialTheme.colorScheme.onSurfaceVariant)
                }
                when(row) {
                    is CombinedRow.Native -> IconButton(enabled=!nativeBusy,onClick={play(row.track)}) {
                        Icon(Icons.Filled.PlayArrow,"Play music")
                    }
                    is CombinedRow.External -> IconButton(onClick={openSource(row.sourcePage)}) {
                        Icon(Icons.Outlined.OpenInNew,"Open source")
                    }
                }
            }
        }
        item(key="mixed-status") {
            if (nativeBusy || externalBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (batchUnavailable) Text("Combined external discovery is not enabled. PeerTube search remains available.",
                style=MaterialTheme.typography.bodySmall)
            if (nativeFailure) TextButton(enabled=resumed && !nativeBusy,onClick={
                if (nativeRestart) onRefresh() else {
                    nativeBusy=true
                    scope.launch { loadNative(nativeCursor); nativeRevision++ }
                }
            }) { Text(if (nativeRestart) "Refresh Music" else "Retry Mobster Music") }
            val failed = external.filter { it.failed }
            if (failed.isNotEmpty() && !batchUnavailable) {
                val available = failed.filter { it.retryAt <= now }
                TextButton(enabled=resumed && !externalBusy && available.isNotEmpty(),onClick={
                    externalBusy=true
                    scope.launch { loadExternal(available); externalRevision++ }
                }) { Text(if (available.isEmpty()) "Sources cooling down" else "Retry unavailable sources") }
            }
            if (external.any { it.status == "refresh" } && !batchUnavailable)
                TextButton(enabled=!externalBusy && !nativeBusy,onClick=onRefresh) { Text("Refresh discovery") }
            if (rows.size >= 400) TextButton(enabled=!externalBusy && !nativeBusy,onClick=onRefresh) { Text("Refresh discovery") }
            else if (!nativeBusy && !externalBusy && !nativeFailure && external.all { it.status == "done" } && nativeCursor == null)
                Text(if(rows.isEmpty()) "No matching results" else "No more results")
        }
    }
}
