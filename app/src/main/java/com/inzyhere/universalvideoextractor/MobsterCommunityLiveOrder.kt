package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material3.*
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.time.Instant

/** Keep the already displayed prefix stable while independently ranked lanes arrive.
 * Native and external identities are disjoint; Pulse expression data never enters ranking. */
internal fun mergeCommunityLiveOrder(previous: List<String>, native: List<String>,
                                     external: List<String>): List<String> {
    val allowed = (native + external).toHashSet()
    val prefix = previous.filter { it in allowed }.distinct()
    val known = prefix.toHashSet()
    val a = native.distinct().filterNot { it in known }
    val b = external.distinct().filterNot { it in known }
    val appended = buildList {
        for (i in 0 until maxOf(a.size,b.size)) {
            a.getOrNull(i)?.let { add(it) }
            b.getOrNull(i)?.let { add(it) }
        }
    }
    return (prefix + appended).distinct()
}

internal fun communityRoomKey(room: MobsterNativeLiveApi.Room) = "live-room:" + room.roomId

@Composable
internal fun CommunityNativeRoomCard(room: MobsterNativeLiveApi.Room, now: Long, wall: Instant,
                                    canWatch: Boolean, onOpen: () -> Unit) {
    val status = room.status(now,wall)
    OutlinedCard(onClick=onOpen,modifier=Modifier.fillMaxWidth().padding(horizontal=12.dp)) {
        Row(Modifier.padding(14.dp).fillMaxWidth(),verticalAlignment=Alignment.CenterVertically,
            horizontalArrangement=Arrangement.spacedBy(12.dp)) {
            Column(Modifier.weight(1f),verticalArrangement=Arrangement.spacedBy(4.dp)) {
                Text(if (status=="Live at last check") "LIVE · Mobster" else status,
                    color=MaterialTheme.colorScheme.primary,style=MaterialTheme.typography.labelMedium)
                Text(room.title,style=MaterialTheme.typography.titleMedium,maxLines=2,
                    overflow=TextOverflow.Ellipsis)
                if (room.creator.isNotBlank()) Text(room.creator,
                    style=MaterialTheme.typography.bodySmall,maxLines=1,overflow=TextOverflow.Ellipsis)
            }
            if (canWatch) Icon(Icons.Outlined.PlayArrow,"Watch live")
            else Text("Open",style=MaterialTheme.typography.labelMedium)
        }
    }
}
