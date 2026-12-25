package com.inzyhere.universalvideoextractor

import android.os.SystemClock
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import java.time.Instant
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/** Preview native rooms within Community; the full room browser owns pagination. */
@Composable
internal fun MobsterCommunityLiveRooms(
    revision: Int,
    onBrowse: () -> Unit,
    onWatch: (MobsterNativeLiveApi.Room) -> Unit
) {
    val owner by MobsterSession.accountId.collectAsState()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var resumed by remember(lifecycle) {
        mutableStateOf(lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED))
    }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, _ ->
            resumed = lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    var rooms by remember(owner, revision) { mutableStateOf(emptyList<MobsterNativeLiveApi.Room>()) }
    var retry by remember(owner, revision) { mutableIntStateOf(0) }
    var loading by remember(owner, revision) { mutableStateOf(false) }
    var failed by remember(owner, revision) { mutableStateOf(false) }
    var clock by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    var wall by remember { mutableStateOf(Instant.now()) }
    LaunchedEffect(owner, revision, retry, resumed) {
        if (!resumed) return@LaunchedEffect
        loading = true
        failed = false
        try {
            val result = MobsterNativeLiveApi.page(owner)
            if (MobsterSession.accountId.value == owner) rooms = result.rooms
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) {
            rooms = emptyList()
            failed = true
        } finally { loading = false }
    }
    LaunchedEffect(resumed) {
        if (resumed) while (true) {
            clock = SystemClock.elapsedRealtime()
            wall = Instant.now()
            delay(5_000)
        }
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = MobsterSpacing.md)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("Live rooms", Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
            TextButton(onClick = onBrowse) { Text("See all") }
        }
        if (loading && rooms.isEmpty()) LinearProgressIndicator(Modifier.fillMaxWidth())
        else if (failed) TextButton(onClick = { retry++ }, enabled = resumed) { Text("Retry live rooms") }
        else if (rooms.isEmpty()) Text("No active or scheduled rooms", style = MaterialTheme.typography.bodySmall)
        if (rooms.isNotEmpty()) LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(rooms, key = { it.roomId }) { room ->
                val status = room.status(clock, wall)
                val playable = owner != null && resumed && MobsterLivePlayback.configured &&
                    room.viewerAccess && status == "Live at last check"
                Surface(onClick = { if (playable) onWatch(room) else onBrowse() },
                    modifier = Modifier.width(210.dp), shape = androidx.compose.foundation.shape.RoundedCornerShape(10.dp),
                    color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = .7f)) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(status, color = MaterialTheme.colorScheme.primary,
                            style = MaterialTheme.typography.labelSmall)
                        Text(room.title, style = MaterialTheme.typography.titleSmall,
                            maxLines = 2, overflow = TextOverflow.Ellipsis)
                        if (room.creator.isNotBlank()) Text(room.creator,
                            style = MaterialTheme.typography.bodySmall, maxLines = 1,
                            overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}
