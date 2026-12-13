package com.inzyhere.universalvideoextractor

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
    val motion = rememberMobsterPlayerMotion(id, initiallyExpanded)
    val density = androidx.compose.ui.platform.LocalDensity.current
    androidx.activity.compose.BackHandler(enabled = motion.progress > .05f) { motion.settle(false) }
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
            val compactVideoHeight = (compactWidth * (9f / 16f)).coerceIn(200.dp, maximumHeight)
            val expandedVideoHeight = (maxWidth * (9f / 16f)).coerceIn(200.dp, maximumHeight)
            val p = motion.progress
            val travel = with(density) { (maxHeight - compactVideoHeight - 48.dp).toPx() }.coerceAtLeast(1f)
            val width = compactWidth + (maxWidth - compactWidth) * p
            val height = compactVideoHeight + (expandedVideoHeight - compactVideoHeight) * p
            val panelHeight = (compactVideoHeight + 48.dp) + (maxHeight - compactVideoHeight - 48.dp) * p
            Surface(Modifier.align(Alignment.BottomEnd).width(width.coerceIn(200.dp, maxWidth))
                .height(panelHeight), shape = RoundedCornerShape(12.dp * (1f - p)),
                color = MaterialTheme.colorScheme.background) {
                Column {
                    Row(Modifier.fillMaxWidth().height(48.dp).mobsterPlayerDrag(motion, travel, onDismiss = onClose),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text(item.title, Modifier.weight(1f).padding(start = 12.dp)
                            .clickable { motion.settle(p < .5f) },
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.titleSmall)
                        IconButton(onClick = { motion.settle(p < .5f) }) {
                            Icon(if (p >= .5f) Icons.Outlined.KeyboardArrowDown else Icons.Outlined.KeyboardArrowUp,
                                if (p >= .5f) "Minimize" else "Expand")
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
                    if (p > .5f) Text(item.title, Modifier.padding(16.dp),
                        style = MaterialTheme.typography.titleLarge, maxLines = 3, overflow = TextOverflow.Ellipsis)
                }
            }
        }
    }
}
