package com.inzyhere.universalvideoextractor

import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.OpenInNew
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** Opt-in discovery, isolated from the ordinary player queue and feed cache. */
@Composable
internal fun MobsterOpenVideoDiscovery(source: MobsterProviderFeedApi.Source,
                                       initialQuery: String, onDismiss: () -> Unit) {
    val owner by MobsterSession.accountId.collectAsState()
    val context = LocalContext.current
    var input by remember(source, owner) { mutableStateOf(initialQuery) }
    var submitted by remember(source, owner) { mutableStateOf("") }
    var generation by remember(source, owner) { mutableIntStateOf(0) }
    var combined by remember(source,owner) { mutableStateOf(source == MobsterProviderFeedApi.Source.HOME_VIDEO) }
    fun submit() {
        val term = input.trim()
        if (term.length in 2..100) { submitted = term; generation++ }
    }
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            Column(Modifier.fillMaxSize().padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(if (combined) "Discover" else if (source == MobsterProviderFeedApi.Source.LIVE_VIDEO) "Open live discovery" else "Open video discovery",
                        Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    IconButton(onClick = onDismiss) { Icon(Icons.Outlined.Close, "Close") }
                }
                OutlinedTextField(input, { input = it.take(100) }, modifier = Modifier.fillMaxWidth(),
                    singleLine = true, label = { Text(if (combined) "Find videos and music" else "Search PeerTube") },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { submit() }),
                    trailingIcon = { TextButton(enabled = input.trim().length >= 2, onClick = { submit() }) { Text("Search") } })
                if (source == MobsterProviderFeedApi.Source.HOME_VIDEO) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        MobsterUnderlineTab("All sources",combined) { combined = true }
                        MobsterUnderlineTab("PeerTube",!combined) { combined = false }
                    }
                }
                if (!combined) Text("Source pages only · Licence and availability not verified",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                key(source, owner, submitted, generation,combined) {
                    if (submitted.isNotEmpty() && combined) {
                        MobsterCombinedDiscoveryResults(owner,submitted,Modifier.weight(1f),
                            onRefresh = { generation++ })
                    } else if (submitted.isNotEmpty()) {
                        MobsterOpenVideoResults(source, owner, submitted,
                            modifier = Modifier.weight(1f), onRefresh = { generation++ },
                            onOpen = { video ->
                                if (MobsterOpenVideoApi.safeSourcePage(video.sourcePage)) {
                                    try {
                                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(video.sourcePage)))
                                    } catch (_: android.content.ActivityNotFoundException) {
                                        Toast.makeText(context, "No browser available", Toast.LENGTH_SHORT).show()
                                    }
                                }
                            })
                    }
                }
            }
        }
    }
}

@Composable
private fun MobsterOpenVideoResults(source: MobsterProviderFeedApi.Source, owner: String?, query: String,
                                    modifier: Modifier, onRefresh: () -> Unit,
                                    onOpen: (MobsterOpenVideo) -> Unit) {
    var rows by remember { mutableStateOf<List<MobsterOpenVideo>>(emptyList()) }
    var next by remember { mutableStateOf<MobsterProviderFeedApi.Continuation?>(null) }
    var busy by remember { mutableStateOf(true) }
    var failure by remember { mutableStateOf<String?>(null) }
    var emptyPages by remember { mutableIntStateOf(0) }
    var failedCursor by remember { mutableStateOf<MobsterProviderFeedApi.Continuation?>(null) }
    var retryGeneration by remember { mutableIntStateOf(0) }
    var refreshRequired by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val list = rememberLazyListState()
    val lifecycle = androidx.lifecycle.compose.LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer = androidx.lifecycle.LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    suspend fun load(cursor: MobsterProviderFeedApi.Continuation?) {
        busy = true
        failure = null
        refreshRequired = false
        failedCursor = cursor
        try {
            val page = MobsterOpenVideoApi.page(source, owner, query, cursor)
            if (MobsterSession.accountId.value == owner) {
                val before = rows.size
                val ids = HashSet<String>()
                val urls = HashSet<String>()
                rows = (rows + page.items).filter { row ->
                    if (row.id in ids || row.sourcePage in urls) false
                    else { ids.add(row.id); urls.add(row.sourcePage); true }
                }
                next = page.next
                emptyPages = MobsterFeedIdentity.noGrowth(before, rows.size, emptyPages)
                if (emptyPages >= 3 && next != null) {
                    refreshRequired = true
                    failure = "No new results in recent pages. Refresh to retry."
                }
            }
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) {
            refreshRequired = e.status == 400 || e.status == 401
            failure = when (e.status) {
                429 -> "Source request limit reached. Try again later."
                400 -> "Discovery expired. Refresh to start again."
                404, 503 -> "Open video source is unavailable."
                else -> "Could not load open videos."
            }
        } catch (_: Exception) { failure = "Could not load open videos." }
        finally { busy = false }
    }
    LaunchedEffect(Unit) { load(null) }
    // Use a one-row buffer: the upstream quota is small and shared globally.
    // A duplicate-only page still changes its cursor and can advance.
    MobsterAutomaticTail(list, retryGeneration, 1, candidate = {
        if (resumed && !busy && failure == null) next else null
    }) { cursor -> load(cursor) }
    LazyColumn(modifier.fillMaxWidth(), state = list, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items(rows, key = { it.id }) { video ->
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(video.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
                    if (video.creator.isNotBlank()) Text(video.creator, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(video.license + if (video.liveState == "none") "" else " · " + video.liveState + " (unverified)",
                        style = MaterialTheme.typography.labelSmall)
                }
                IconButton(onClick = { onOpen(video) }) { Icon(Icons.Outlined.OpenInNew, "Open original source") }
            }
        }
        item(key = "open-video-status") {
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            else if (failure != null) {
                Text(failure.orEmpty(), style = MaterialTheme.typography.bodySmall)
                TextButton(enabled = resumed, onClick = {
                    if (refreshRequired) onRefresh()
                    else if (!busy) {
                        busy = true
                        scope.launch { load(failedCursor); retryGeneration++ }
                    }
                }) { Text(if (refreshRequired) "Refresh" else "Retry") }
            } else if (next == null && rows.isEmpty()) Text("No matching videos")
            else if (next == null) Text("No more results", style = MaterialTheme.typography.bodySmall)
            else if (rows.isEmpty()) Text("Searching more results…", style = MaterialTheme.typography.bodySmall)
        }
    }
}
