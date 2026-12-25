package com.inzyhere.universalvideoextractor

import android.os.SystemClock
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.delay

/** Explicit opt-in room browsing, never attached to the existing player or feed cache. */
@Composable
internal fun MobsterNativeLiveDiscovery(onDismiss: () -> Unit) {
    MobsterNativeLiveDiscovery(onDismiss, initialRoom = null)
}

@Composable
internal fun MobsterNativeLiveDiscovery(onDismiss: () -> Unit,
                                       initialRoom: MobsterNativeLiveApi.Room?) {
    val owner by MobsterSession.accountId.collectAsState()
    var generation by remember(owner) { mutableIntStateOf(0) }
    val initialOwner = remember { owner }
    var watching by remember(owner) {
        mutableStateOf(initialRoom.takeIf { owner != null && owner == initialOwner })
    }
    var managing by remember(owner) { mutableStateOf(false) }
    fun close() {
        if (watching != null) { watching = null; generation++ }
        else if (managing) { managing = false; generation++ }
        else onDismiss()
    }
    Dialog(onDismissRequest = { close() }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            val selectedRoom = watching
            if (selectedRoom != null && owner != null && !managing) {
                key(owner,selectedRoom.roomId) {
                    MobsterImmersiveLiveViewer(owner!!,selectedRoom,onClose={close()})
                }
            } else Column(Modifier.fillMaxSize().padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { close() }) { Icon(Icons.Outlined.ArrowBack, "Back") }
                    Text(if (managing) "Live studio" else "Live rooms", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    if (owner != null && !managing && watching == null) TextButton(onClick = { managing = true }) { Text("Studio") }
                }
                if (managing && owner != null) {
                    key(owner) { MobsterLiveStudio(owner!!, Modifier.weight(1f)) }
                } else {
                    if (!MobsterLivePlayback.configured) Text("Room discovery only · Streaming not configured",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    key(owner, generation) {
                        NativeLiveRoomList(owner, Modifier.weight(1f), onRefresh = { generation++ },
                            onWatch = { watching = it })
                    }
                }
            }
        }
    }
}

@Composable
private fun NativeLiveRoomList(owner: String?, modifier: Modifier, onRefresh: () -> Unit,
                               onWatch: (MobsterNativeLiveApi.Room) -> Unit) {
    var rooms by remember { mutableStateOf<List<MobsterNativeLiveApi.Room>>(emptyList()) }
    var next by remember { mutableStateOf<MobsterNativeLiveApi.Continuation?>(null) }
    var busy by remember { mutableStateOf(false) }
    var initialComplete by remember { mutableStateOf(false) }
    var failure by remember { mutableStateOf<String?>(null) }
    var capped by remember { mutableStateOf(false) }
    var emptyPages by remember { mutableIntStateOf(0) }
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    var wall by remember { mutableStateOf(Instant.now()) }
    val list = rememberLazyListState()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) { mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    LaunchedEffect(resumed) {
        if (resumed) while (true) {
            now = SystemClock.elapsedRealtime()
            wall = Instant.now()
            delay(5_000L)
        }
    }
    suspend fun load(cursor: MobsterNativeLiveApi.Continuation?) {
        if (busy || !resumed) return
        busy = true
        failure = null
        val started = MobsterFeedMetrics.now()
        try {
            val result = MobsterNativeLiveApi.page(owner, cursor)
            currentCoroutineContext().ensureActive()
            if (MobsterSession.accountId.value != owner) return
            val before = rooms.size
            rooms = (rooms + result.rooms).distinctBy { it.roomId }
            next = result.next
            emptyPages = MobsterFeedIdentity.noGrowth(before, rooms.size, emptyPages)
            if (emptyPages >= 3 && next != null) failure = "No new rooms in recent pages. Refresh to retry."
            capped = result.capped
            now = SystemClock.elapsedRealtime()
            wall = Instant.now()
            initialComplete = true
            MobsterFeedMetrics.page(MobsterFeedMetrics.Surface.LIVE, cursor != null, started, rooms.size - before)
        } catch (e: CancellationException) { throw e }
        catch (e: AccountError) {
            initialComplete = true
            failure = when (e.status) {
                429 -> "Request limit reached. Refresh later."
                401 -> "Session expired. Refresh or sign in again."
                400 -> "Live discovery is unavailable or expired. Refresh to retry."
                404, 503 -> "Native Live rooms are not available yet."
                else -> "Could not load Live rooms."
            }
        } catch (_: Exception) {
            initialComplete = true
            failure = "Could not load Live rooms."
        } finally { busy = false }
    }
    LaunchedEffect(resumed) {
        if (resumed && !initialComplete) load(null)
    }
    MobsterAutomaticTail(list, owner to resumed, MobsterFeedLookahead.LIVE, candidate = {
        if (resumed && initialComplete && !busy && failure == null) next else null
    }) { cursor -> load(cursor) }

    val formatter = remember {
        DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT)
            .withZone(ZoneId.systemDefault())
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Spacer(Modifier.weight(1f))
        IconButton(onClick = onRefresh, enabled = !busy && resumed) { Icon(Icons.Outlined.Refresh, "Refresh rooms") }
    }
    LazyColumn(modifier.fillMaxWidth(), state = list, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        items(rooms, key = { it.roomId }) { room ->
            Row(Modifier.fillMaxWidth().padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Surface(modifier = Modifier.size(48.dp), shape = androidx.compose.foundation.shape.CircleShape,
                    color = MaterialTheme.colorScheme.surfaceVariant) {
                    Box(contentAlignment = Alignment.Center) {
                        Text(room.creator.ifBlank { room.title }.firstOrNull()?.uppercase() ?: "•",
                            style = MaterialTheme.typography.titleMedium)
                    }
                }
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(room.title, style = MaterialTheme.typography.bodyLarge, maxLines = 2,
                        overflow = TextOverflow.Ellipsis)
                    Text(listOf(room.status(now, wall), room.creator).filter { it.isNotBlank() }.joinToString(" · "),
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(formatter.format(room.start), style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (MobsterLivePlayback.configured && room.viewerAccess && room.state == "live" && wall.isBefore(room.end)) {
                    TextButton(enabled = owner != null && resumed && room.status(now, wall) == "Live at last check",
                        onClick = { onWatch(room) }) { Text(if (owner == null) "Sign in to watch" else "Join") }
                }
            }
            HorizontalDivider()
        }
        item(key = "native-live-status") {
            when {
                busy || !initialComplete -> LinearProgressIndicator(Modifier.fillMaxWidth())
                failure != null -> {
                    Text(failure.orEmpty(), style = MaterialTheme.typography.bodyMedium)
                    TextButton(onClick = onRefresh, enabled = resumed) { Text("Refresh") }
                }
                capped -> Text("Refresh to discover more rooms.", style = MaterialTheme.typography.bodySmall)
                rooms.isEmpty() && next == null -> Text("No scheduled or active rooms")
                next == null -> Text("No more rooms", style = MaterialTheme.typography.bodySmall)
                else -> Text("Finding more rooms…", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
