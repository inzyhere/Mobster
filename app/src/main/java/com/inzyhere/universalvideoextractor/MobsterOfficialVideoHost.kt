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
internal fun MobsterOfficialVideoHost(item: PlayerQueueItem, modifier: Modifier,
                                      initialPositionMs: Long = 0L, initialPlaying: Boolean = true,
                                      initiallyExpanded: Boolean = false, onClose: () -> Unit) {
    val id = youtubeVideoId(item.url) ?: return
    val context = LocalContext.current
    var expanded by remember(id) { mutableStateOf(initiallyExpanded) }
    var dragY by remember(id) { mutableFloatStateOf(0f) }
    val density = androidx.compose.ui.platform.LocalDensity.current
    androidx.activity.compose.BackHandler(enabled = expanded) { expanded = false }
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
            val drag = with(density) { dragY.toDp() }
            val targetWidth = ((if (expanded) maxWidth else compactWidth) - drag)
                .coerceIn(compactWidth, maxWidth)
            val animatedWidth by animateDpAsState(targetWidth,
                spring(dampingRatio = 0.85f), label = "Official player width")
            val expandedHeight = (maxWidth * (9f / 16f)).coerceIn(200.dp, maximumHeight)
            val compactHeight = (compactWidth * (9f / 16f)).coerceIn(200.dp, maximumHeight)
            val targetHeight = ((if (expanded) expandedHeight else compactHeight) - drag)
                .coerceIn(200.dp, expandedHeight)
            val animatedHeight by animateDpAsState(targetHeight,
                spring(dampingRatio = 0.85f), label = "Official player height")
            val width = if (dragY != 0f) targetWidth else animatedWidth
            val height = if (dragY != 0f) targetHeight else animatedHeight
            Surface(Modifier.align(Alignment.CenterEnd).width(width.coerceIn(200.dp, maxWidth)),
                shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.surface, shadowElevation = 4.dp) {
                Column {
                    Row(Modifier.fillMaxWidth().height(48.dp).pointerInput(id) {
                        detectVerticalDragGestures(
                            onDragStart = { dragY = 0f },
                            onVerticalDrag = { change, amount -> change.consume(); dragY += amount },
                            onDragEnd = {
                                if (dragY < -36.dp.toPx()) expanded = true
                                else if (dragY > 36.dp.toPx()) expanded = false
                                dragY = 0f
                            },
                            onDragCancel = { dragY = 0f }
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
                        shouldPlay = initialPlaying, initialPositionMs = initialPositionMs,
                        resumeProgress = true, providerControls = true
                    )
                }
            }
        }
    }
}
