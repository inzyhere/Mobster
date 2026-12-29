@file:androidx.annotation.OptIn(markerClass = [androidx.media3.common.util.UnstableApi::class])
package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.launch

internal sealed interface CommunityLiveEntry {
    val key: String
    val title: String
    data class Native(val room: MobsterNativeLiveApi.Room) : CommunityLiveEntry {
        override val key = communityRoomKey(room)
        override val title = room.title
    }
    data class External(val item: PlayerQueueItem, val provider: String,
                        val providerStreamId: String?, val pulseId: String?) : CommunityLiveEntry {
        override val key = item.url
        override val title = item.title
    }
}

/** Bound the pager to the loaded feed metadata; no adjacent source resolution. */
internal fun communityViewerWindow(rows: List<CommunityLiveEntry>, selected: String): List<CommunityLiveEntry> {
    val unique = rows.distinctBy { it.key }
    val index = unique.indexOfFirst { it.key == selected }
    if (index < 0) return emptyList()
    val start = (index-10).coerceAtLeast(0)
    return unique.drop(start).take(40)
}

@OptIn(ExperimentalFoundationApi::class, androidx.media3.common.util.UnstableApi::class)
@Composable
internal fun MobsterCommunitySwipeViewer(owner: String?, entries: List<CommunityLiveEntry>,
                                         initialKey: String, onClose: () -> Unit) {
    if (entries.isEmpty()) return
    val account by MobsterSession.accountId.collectAsState()
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val resumed = lifecycle.isAtLeast(Lifecycle.State.RESUMED)
    val pager = rememberPagerState(initialPage=entries.indexOfFirst { it.key==initialKey }.coerceAtLeast(0)) { entries.size }
    val scope = rememberCoroutineScope()
    LaunchedEffect(account) { if (account != owner) onClose() }
    Dialog(onDismissRequest=onClose,properties=DialogProperties(usePlatformDefaultWidth=false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            VerticalPager(state=pager,modifier=Modifier.fillMaxSize(),key={ entries[it].key },
                beyondViewportPageCount=0) { index ->
                val entry=entries[index]
                if (index==pager.settledPage && resumed && account==owner) {
                    key(entry.key,owner) {
                        when(entry) {
                            is CommunityLiveEntry.Native -> if (owner!=null)
                                MobsterProtectedLivePlayer(owner,entry.room,Modifier.fillMaxSize(),immersive=true)
                            else Text("Sign in to watch",color=Color.White)
                            is CommunityLiveEntry.External -> CommunityExternalLivePlayer(entry)
                        }
                    }
                } else Box(Modifier.fillMaxSize(),contentAlignment=Alignment.Center) {
                    Text(entry.title,color=Color.White,modifier=Modifier.padding(24.dp))
                }
            }
            Row(Modifier.align(Alignment.TopStart).fillMaxWidth().statusBarsPadding().padding(8.dp),
                verticalAlignment=Alignment.CenterVertically) {
                IconButton(onClick=onClose) { Icon(Icons.Outlined.Close,"Close live viewer",tint=Color.White) }
                Spacer(Modifier.weight(1f))
                if (pager.settledPage>0) TextButton(onClick={
                    scope.launch { pager.animateScrollToPage(pager.settledPage-1) }
                }) { Text("Previous",color=Color.White) }
                if (pager.settledPage<entries.lastIndex) TextButton(onClick={
                    scope.launch { pager.animateScrollToPage(pager.settledPage+1) }
                }) { Text("Next",color=Color.White) }
            }
        }
    }
}

@Composable
internal fun CommunityExternalLivePlayer(entry: CommunityLiveEntry.External) {
    var started by remember(entry.key) { mutableStateOf(false) }
    var ended by remember(entry.key) { mutableStateOf(false) }
    val item=entry.item
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        ResolvedMediaPlayer(pageUrl=item.url,mediaTitle=item.title,requestHeadersJson="{}",
            modifier=Modifier.fillMaxSize(),thumbnailUrl=item.thumbnail,uploader=item.uploader,
            platform=item.platform,recommendationSurface="live",showPlayerMenu=false,
            onPlaybackStarted={started=true},onEnded={ended=true},foregroundOnly=true)
        if (started && !ended && entry.pulseId!=null && entry.providerStreamId!=null) {
            MobsterPulseOverlay(entry.pulseId,entry.provider,entry.providerStreamId,
                modifier=Modifier.padding(top=120.dp,bottom=72.dp),compact=true)
        }
        Column(Modifier.align(Alignment.TopStart).fillMaxWidth().statusBarsPadding().padding(top=56.dp)
            .background(Brush.verticalGradient(listOf(Color.Black.copy(alpha=.75f),Color.Transparent)))
            .padding(horizontal=14.dp,vertical=8.dp)) {
            Text(if (ended) "Broadcast ended" else "LIVE · "+item.platform,
                color=Color.White,style=MaterialTheme.typography.labelMedium)
            Text(item.title,color=Color.White,style=MaterialTheme.typography.titleMedium,
                maxLines=2,overflow=TextOverflow.Ellipsis)
            if (item.uploader.isNotBlank()) Text(item.uploader,color=Color.White,
                style=MaterialTheme.typography.bodySmall,maxLines=1,overflow=TextOverflow.Ellipsis)
        }
    }
}
