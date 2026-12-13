package com.inzyhere.universalvideoextractor

import android.app.Activity
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material.icons.outlined.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.draw.blur
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MusicNowPlayingScreen(
    modifier: Modifier = Modifier,
    title: String,
    artist: String,
    artworkUrl: String,
    positionMs: Long,
    durationMs: Long,
    isPlaying: Boolean,
    isBuffering: Boolean,
    canGoPrevious: Boolean,
    canGoNext: Boolean,
    onPlayPause: () -> Unit,
    onPrevious: () -> Unit,
    onNext: () -> Unit,
    shuffleEnabled: Boolean,
    repeatMode: Int,
    onShuffleToggle: () -> Unit,
    onRepeatCycle: () -> Unit,
    queueItems: List<PlayerQueueItem>,
    onQueueItemClick: (Int) -> Unit,
    onSeek: (Long) -> Unit,
    volume: Float = 1f,
    onVolumeChange: ((Float) -> Unit)? = null,
    onDownload: (() -> Unit)? = null,
    onOpenDownloads: (() -> Unit)? = null,
    album: String = "",
    localArtwork: android.graphics.Bitmap? = null,
    playbackReady: Boolean = true,
    playbackError: String = "",
    onRetry: (() -> Unit)? = null,
    liked: Boolean = false,
    disliked: Boolean = false,
    saved: Boolean = false,
    onLike: (() -> Unit)? = null,
    onDislike: (() -> Unit)? = null,
    onSave: (() -> Unit)? = null,
    onMinimize: (() -> Unit)? = null,
    headerDrag: Modifier? = null
) {
    val activity = LocalContext.current as? Activity
    val minimize = onMinimize ?: { activity?.finish(); Unit }
    val colors = MaterialTheme.colorScheme
    val foreground = colors.onBackground
    val secondary = colors.onSurfaceVariant
    val accent = colors.primary
    val duration = durationMs.coerceAtLeast(0L)
    val latestSeek by rememberUpdatedState(onSeek)
    val latestPosition by rememberUpdatedState(positionMs)
    val latestDuration by rememberUpdatedState(duration)
    val latestVolume by rememberUpdatedState(volume)
    val latestVolumeChange by rememberUpdatedState(onVolumeChange)
    val latestReady by rememberUpdatedState(playbackReady)
    fun seekRelative(delta: Long) {
        if (latestReady && latestDuration > 0) latestSeek((latestPosition + delta).coerceIn(0L, latestDuration))
    }
    var showQueue by remember { mutableStateOf(false) }
    var showInfo by remember { mutableStateOf(false) }
    var showMenu by remember { mutableStateOf(false) }
    BoxWithConstraints(modifier.fillMaxSize().background(colors.background)) {
        val artwork = localArtwork ?: artworkUrl.takeIf { it.isNotBlank() }
        if (artwork != null) AsyncImage(artwork, null,
            Modifier.matchParentSize().then(if (android.os.Build.VERSION.SDK_INT >= 31)
                Modifier.blur(64.dp) else Modifier), contentScale = ContentScale.Crop, alpha = .20f)
        Box(Modifier.matchParentSize().background(androidx.compose.ui.graphics.Brush.verticalGradient(
            listOf(colors.background.copy(alpha = .60f), colors.background.copy(alpha = .92f), colors.background))))
        val artworkSize = minOf(maxWidth - 48.dp, maxHeight * .46f, 420.dp).coerceAtLeast(100.dp)
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.fillMaxWidth().height(48.dp).then(headerDrag ?: Modifier.pointerInput(activity) {
                var total = 0f
                detectVerticalDragGestures(onDragStart = { total = 0f },
                    onVerticalDrag = { change, amount -> change.consume(); total += amount },
                    onDragEnd = { if (total > 48.dp.toPx()) minimize() })
            })) {
                IconButton(onClick = minimize, modifier = Modifier.align(Alignment.CenterStart)) {
                    Icon(Icons.Outlined.KeyboardArrowDown, "Minimize music player", Modifier.size(30.dp), tint = foreground)
                }
                Box(Modifier.align(Alignment.Center).size(36.dp, 5.dp)
                    .background(secondary.copy(alpha = .4f), RoundedCornerShape(4.dp)))
                Box(Modifier.align(Alignment.CenterEnd)) {
                    IconButton(onClick = { showMenu = true }) { Icon(Icons.Outlined.MoreHoriz, "Track actions", tint = foreground) }
                    DropdownMenu(expanded = showMenu, onDismissRequest = { showMenu = false }) {
                        if (onDownload != null) DropdownMenuItem(text = { Text("Download audio") },
                            leadingIcon = { Icon(Icons.Outlined.Download, null) },
                            onClick = { showMenu = false; onDownload() })
                        if (onOpenDownloads != null) DropdownMenuItem(text = { Text("Downloads") },
                            onClick = { showMenu = false; onOpenDownloads() })
                        DropdownMenuItem(text = { Text("Track details") },
                            onClick = { showMenu = false; showInfo = true })
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            Surface(Modifier.size(artworkSize)
                .pointerInput(title) {
                    detectTapGestures(onDoubleTap = { offset ->
                        seekRelative(if (offset.x >= size.width / 2f) 10_000L else -10_000L)
                    })
                }
                .pointerInput(title) {
                    var gestureVolume = 0f
                    detectVerticalDragGestures(
                        onDragStart = { gestureVolume = latestVolume },
                        onVerticalDrag = { change, amount ->
                            change.consume()
                            if (latestReady) {
                                gestureVolume = (gestureVolume - amount / size.height.coerceAtLeast(1)).coerceIn(0f, 1f)
                                latestVolumeChange?.invoke(gestureVolume)
                            }
                        })
                }
                .semantics {
                    customActions = listOf(
                        CustomAccessibilityAction("Seek back 10 seconds") { seekRelative(-10_000L); latestReady },
                        CustomAccessibilityAction("Seek forward 10 seconds") { seekRelative(10_000L); latestReady },
                        CustomAccessibilityAction("Increase volume") {
                            if (latestReady) latestVolumeChange?.invoke((latestVolume + .1f).coerceAtMost(1f)); latestReady
                        },
                        CustomAccessibilityAction("Decrease volume") {
                            if (latestReady) latestVolumeChange?.invoke((latestVolume - .1f).coerceAtLeast(0f)); latestReady
                        })
                }, shape = RoundedCornerShape(14.dp),
                color = MaterialTheme.colorScheme.background,
                border = androidx.compose.foundation.BorderStroke(1.dp, colors.outline.copy(alpha = .24f))) {
                if (localArtwork != null) AsyncImage(localArtwork, "Artwork for $title",
                    Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                else if (artworkUrl.isNotBlank()) AsyncImage(artworkUrl, "Artwork for $title",
                    Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                else Box(contentAlignment = Alignment.Center) {
                    Icon(Icons.Outlined.MusicNote, null, Modifier.size(68.dp), tint = secondary)
                }
            }
            Spacer(Modifier.height(24.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(title.ifBlank { "Unknown track" }, color = foreground,
                        style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (artist.isNotBlank()) Text(artist, color = secondary,
                        style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                if (onDownload != null) IconButton(onClick = onDownload) {
                    Icon(Icons.Outlined.Download, "Download audio", tint = accent)
                }
            }
            if (playbackError.isNotBlank()) {
                Text(playbackError, color = foreground, style = MaterialTheme.typography.bodyMedium)
                if (onRetry != null) TextButton(onClick = onRetry) { Text("Retry audio") }
            }
            Spacer(Modifier.height(6.dp))
            LinearProgressIndicator(progress = {
                if (duration > 0) (positionMs.toDouble() / duration).toFloat().coerceIn(0f, 1f) else 0f
            }, modifier = Modifier.fillMaxWidth().height(3.dp), color = accent,
                trackColor = foreground.copy(alpha = .12f))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(formatMusicTime(positionMs), color = secondary, style = MaterialTheme.typography.labelSmall)
                Text("-" + formatMusicTime((duration - positionMs).coerceAtLeast(0L)),
                    color = secondary, style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.height(18.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onPrevious, enabled = canGoPrevious, modifier = Modifier.size(64.dp)) {
                    Icon(Icons.Filled.SkipPrevious, "Previous track", Modifier.size(48.dp), tint = if (canGoPrevious) foreground else foreground.copy(alpha = .3f))
                }
                IconButton(onClick = onPlayPause, enabled = playbackReady, modifier = Modifier.size(76.dp)) {
                    if (isBuffering && playbackError.isBlank()) CircularProgressIndicator(Modifier.size(32.dp), color = foreground)
                    else Icon(if (isPlaying) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                        if (isPlaying) "Pause" else "Play", Modifier.size(62.dp), tint = if (playbackReady) foreground else foreground.copy(alpha = .3f))
                }
                IconButton(onClick = onNext, enabled = canGoNext, modifier = Modifier.size(64.dp)) {
                    Icon(Icons.Filled.SkipNext, "Next track", Modifier.size(48.dp), tint = if (canGoNext) foreground else foreground.copy(alpha = .3f))
                }
            }
            Spacer(Modifier.height(16.dp))
            if (onLike != null || onDislike != null || onSave != null) Row(
                Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                if (onLike != null) IconButton(onClick = onLike) {
                    Icon(if (liked) Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp,
                        if (liked) "Unlike" else "Like", tint = if (liked) accent else foreground)
                }
                if (onDislike != null) IconButton(onClick = onDislike) {
                    Icon(if (disliked) Icons.Filled.ThumbDown else Icons.Outlined.ThumbDown,
                        if (disliked) "Remove dislike" else "Dislike", tint = if (disliked) accent else foreground)
                }
                if (onSave != null) IconButton(onClick = onSave) {
                    Icon(if (saved) Icons.Filled.Bookmark else Icons.Outlined.BookmarkBorder,
                        if (saved) "Remove from saved music" else "Save music", tint = if (saved) accent else foreground)
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onShuffleToggle, enabled = playbackReady) {
                    Icon(Icons.Outlined.Shuffle, if (shuffleEnabled) "Shuffle on" else "Shuffle off",
                        tint = if (shuffleEnabled) accent else secondary)
                }
                IconButton(onClick = onRepeatCycle, enabled = playbackReady) {
                    Icon(if (repeatMode == 1) Icons.Outlined.RepeatOne else Icons.Outlined.Repeat,
                        when (repeatMode) { 1 -> "Repeat one"; 2 -> "Repeat all"; else -> "Repeat off" },
                        tint = if (repeatMode != 0) accent else secondary)
                }
                IconButton(onClick = { showInfo = true }) { Icon(Icons.Outlined.Info, "Track information", tint = accent) }
                IconButton(onClick = { showQueue = true }) { Icon(Icons.Outlined.QueueMusic, "Playing next", tint = accent) }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
    if (showQueue) ModalBottomSheet(onDismissRequest = { showQueue = false }) {
        Column(Modifier.fillMaxWidth().heightIn(max = 540.dp).verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 12.dp)) {
            Text("Playing next", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Text(title, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(vertical = 12.dp),
                maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (queueItems.isEmpty()) Text("Queue is empty.", style = MaterialTheme.typography.bodyMedium)
            queueItems.forEachIndexed { index, item ->
                Row(Modifier.fillMaxWidth().clickable { onQueueItemClick(index); showQueue = false }.padding(vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Surface(Modifier.size(48.dp), shape = RoundedCornerShape(6.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                        if (item.thumbnail.isNotBlank()) AsyncImage(item.thumbnail, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                        else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null) }
                    }
                    Column(Modifier.weight(1f)) {
                        Text(item.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
                        Text(item.artist.ifBlank { item.uploader }, maxLines = 1, overflow = TextOverflow.Ellipsis,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
    if (showInfo) AlertDialog(onDismissRequest = { showInfo = false }, title = { Text("Track details") },
        text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title)
            if (artist.isNotBlank()) Text(artist)
            if (album.isNotBlank()) Text(album)
            if (duration > 0L) Text(formatMusicTime(duration))
        } }, confirmButton = { TextButton(onClick = { showInfo = false }) { Text("Done") } })
}

private fun formatMusicTime(milliseconds: Long): String {
    val total = milliseconds.coerceAtLeast(0L) / 1000L
    return if (total >= 3600L) "%d:%02d:%02d".format(total / 3600, total / 60 % 60, total % 60)
    else "%d:%02d".format(total / 60, total % 60)
}
