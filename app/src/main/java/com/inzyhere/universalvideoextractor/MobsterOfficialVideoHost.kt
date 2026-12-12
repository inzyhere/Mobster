package com.inzyhere.universalvideoextractor

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.KeyboardArrowUp
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/** One visible official embed stays mounted during compact/expanded transitions.
 * Provider controls remain unobstructed; resizing gestures are on a separate row.
 * https://developers.google.com/youtube/terms/required-minimum-functionality
 */
@Composable
internal fun MobsterOfficialVideoHost(item: PlayerQueueItem, modifier: Modifier, onClose: () -> Unit) {
    val id = youtubeVideoId(item.url) ?: return
    val context = LocalContext.current
    var expanded by remember(id) { mutableStateOf(false) }
    BoxWithConstraints(modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)) {
        if (maxWidth < 200.dp || maxHeight < 256.dp) {
            // Never render an undersized iframe in split screen or short windows.
            Surface(Modifier.align(Alignment.CenterEnd), shape = RoundedCornerShape(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = {
                        runCatching { context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW,
                            android.net.Uri.parse("https://www.youtube.com/watch?v=" + id))) }
                        onClose()
                    }) { Text("Open on YouTube") }
                    IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Close player") }
                }
            }
        } else {
            val compactWidth = minOf(320.dp, maxWidth)
            val maximumHeight = maxHeight - 56.dp
            val width by animateDpAsState(if (expanded) maxWidth else compactWidth,
                spring(dampingRatio = 0.85f), label = "Official player width")
            val height by animateDpAsState(
                if (expanded) minOf(maximumHeight, maxOf(200.dp, maxWidth * 0.8f)) else 200.dp,
                spring(dampingRatio = 0.85f), label = "Official player height")
            Surface(Modifier.align(Alignment.CenterEnd).width(width.coerceIn(200.dp, maxWidth)),
                shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surface, shadowElevation = 4.dp) {
                Column {
                    Row(Modifier.fillMaxWidth().height(48.dp).pointerInput(id) {
                        var dy = 0f
                        detectVerticalDragGestures(
                            onDragStart = { dy = 0f },
                            onVerticalDrag = { change, amount -> change.consume(); dy += amount },
                            onDragEnd = {
                                if (dy < -24.dp.toPx()) expanded = true
                                else if (dy > 24.dp.toPx()) expanded = false
                            }
                        )
                    }, verticalAlignment = Alignment.CenterVertically) {
                        Text(item.title, Modifier.weight(1f).padding(start = 12.dp),
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.titleSmall)
                        IconButton(onClick = { expanded = !expanded }) {
                            Icon(if (expanded) Icons.Outlined.KeyboardArrowDown else Icons.Outlined.KeyboardArrowUp,
                                if (expanded) "Minimize" else "Expand")
                        }
                        IconButton(onClick = onClose) { Icon(Icons.Outlined.Close, "Close player") }
                    }
                    YouTubeCustomPlayer(
                        videoId = id, mediaTitle = item.title,
                        modifier = Modifier.fillMaxWidth().height(height.coerceIn(200.dp, maximumHeight)),
                        isFullscreen = false, onToggleFullscreen = {},
                        onDownload = {}, onPlaybackStarted = {},
                        shouldPlay = true, resumeProgress = true,
                        providerControls = true
                    )
                }
            }
        }
    }
}
