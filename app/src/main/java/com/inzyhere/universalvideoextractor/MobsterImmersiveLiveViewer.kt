@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.time.Instant

/** Metadata lookahead only. Never issue a protected playback grant for an adjacent page. */
internal fun mergeLiveViewerRooms(
    existing: List<MobsterNativeLiveApi.Room>,
    incoming: List<MobsterNativeLiveApi.Room>,
    now: Instant
): List<MobsterNativeLiveApi.Room> {
    val fresh = incoming.filter { it.viewerAccess && it.state == "live" && now.isBefore(it.end) }
        .associateBy { it.roomId }
    return (existing.map { fresh[it.roomId] ?: it } + fresh.values).distinctBy { it.roomId }
}

@OptIn(ExperimentalFoundationApi::class, androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun MobsterImmersiveLiveViewer(
    owner: String,
    initial: MobsterNativeLiveApi.Room,
    onClose: () -> Unit,
    modifier: Modifier = Modifier
) {
    val account by MobsterSession.accountId.collectAsState()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    var rooms by remember(owner,initial.roomId) { mutableStateOf(listOf(initial)) }
    var next by remember(owner,initial.roomId) { mutableStateOf<MobsterNativeLiveApi.Continuation?>(null) }
    var loaded by remember(owner,initial.roomId) { mutableStateOf(false) }
    var loading by remember(owner,initial.roomId) { mutableStateOf(false) }
    var failure by remember(owner,initial.roomId) { mutableStateOf(false) }
    var retry by remember(owner,initial.roomId) { mutableIntStateOf(0) }
    var noGrowth by remember(owner,initial.roomId) { mutableIntStateOf(0) }
    val pager = rememberPagerState { rooms.size }
    val scope = rememberCoroutineScope()

    LaunchedEffect(account) {
        if (account != owner) onClose()
    }
    LaunchedEffect(owner, resumed, pager.settledPage, retry) {
        if (!resumed || account != owner || failure) return@LaunchedEffect
        if (loaded && (next == null || noGrowth >= 3 || pager.settledPage < rooms.lastIndex - 1)) return@LaunchedEffect
        loading = true
        failure = false
        try {
            do {
                val result = MobsterNativeLiveApi.page(owner, if (loaded) next else null)
                if (MobsterSession.accountId.value != owner) return@LaunchedEffect
                val previous = rooms.size
                rooms = mergeLiveViewerRooms(rooms,result.rooms,Instant.now())
                next = result.next
                loaded = true
                noGrowth = if (rooms.size == previous) noGrowth + 1 else 0
            } while (next != null && noGrowth < 3 && pager.settledPage >= rooms.lastIndex-1)
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { failure = true }
        finally { loading = false }
    }

    // The settled room alone owns the protected player and its chat/Pulse subscriptions.
    // No pre-created players, audio from adjacent rooms or background media grants.
    Box(modifier.fillMaxSize().background(Color.Black)) {
        VerticalPager(state = pager, modifier = Modifier.fillMaxSize(),
            key = { rooms[it].roomId }, beyondViewportPageCount = 0) { index ->
            val room = rooms[index]
            if (index == pager.settledPage && account == owner && resumed) {
                key(owner,room.roomId) {
                    MobsterProtectedLivePlayer(owner,room,Modifier.fillMaxSize(),immersive=true)
                }
            } else Box(Modifier.fillMaxSize().background(Color.Black),contentAlignment=Alignment.Center) {
                Text(room.title,color=Color.White,style=MaterialTheme.typography.titleMedium,
                    modifier=Modifier.padding(24.dp))
            }
        }
        Row(Modifier.align(Alignment.TopStart).fillMaxWidth().statusBarsPadding().padding(8.dp),
            verticalAlignment=Alignment.CenterVertically) {
            IconButton(onClick=onClose) {
                Icon(Icons.Outlined.ArrowBack,"Back to live rooms",tint=Color.White)
            }
            Text("Live room", Modifier.weight(1f), color = Color.White, style = MaterialTheme.typography.titleMedium)
            if (loading) CircularProgressIndicator(Modifier.size(20.dp),strokeWidth=2.dp,color=Color.White)
            if (failure || (noGrowth >= 3 && next != null)) TextButton(onClick={
                failure=false
                noGrowth=0
                retry++
            }) { Text("Retry rooms",color=Color.White) }
            if (pager.settledPage > 0) TextButton(onClick={
                scope.launch { pager.animateScrollToPage((pager.settledPage-1).coerceAtLeast(0)) }
            }) { Text("Previous",color=Color.White) }
            if (pager.settledPage < rooms.lastIndex) TextButton(onClick={
                scope.launch { pager.animateScrollToPage((pager.settledPage+1).coerceAtMost(rooms.lastIndex)) }
            }) { Text("Next",color=Color.White) }
        }
    }
}
