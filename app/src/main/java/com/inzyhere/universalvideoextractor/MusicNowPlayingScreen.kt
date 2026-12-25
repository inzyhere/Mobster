package com.inzyhere.universalvideoextractor

import android.app.Activity
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.semantics.contentDescription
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
import androidx.compose.ui.platform.LocalDensity
import kotlinx.coroutines.launch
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
    queueItems: List<MusicOccurrence<PlayerQueueItem>>,
    queueCurrentId: String,
    queueSessionId: String,
    onQueueItemClick: (String) -> Unit,
    onQueueMove: (String, Int) -> Unit,
    onQueueRemove: (String) -> MusicTimeline.Removed<PlayerQueueItem>?,
    onQueueUndo: (MusicTimeline.Removed<PlayerQueueItem>, String) -> Unit,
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
    headerDrag: Modifier? = null,
    creatorAction: (@Composable () -> Unit)? = null
) {
    val activity = LocalContext.current as? Activity
    val minimize = onMinimize ?: { activity?.finish(); Unit }
    val colors = MaterialTheme.colorScheme
    val foreground = colors.onBackground
    val secondary = colors.onSurfaceVariant
    val accent = colors.primary
    val duration = durationMs.coerceAtLeast(0L)
    val latestPrevious by rememberUpdatedState(onPrevious)
    val latestNext by rememberUpdatedState(onNext)
    val latestCanGoPrevious by rememberUpdatedState(canGoPrevious)
    val latestCanGoNext by rememberUpdatedState(canGoNext)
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
        val artworkSize = minOf(maxWidth - 48.dp, maxHeight - 350.dp, 420.dp).coerceAtLeast(112.dp)
        Column(Modifier.widthIn(max = 492.dp).fillMaxSize().align(Alignment.TopCenter)
            .verticalScroll(rememberScrollState()).padding(horizontal = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.fillMaxWidth().height(48.dp).then(headerDrag ?: Modifier.pointerInput(activity) {
                var total = 0f
                detectVerticalDragGestures(onDragStart = { total = 0f },
                    onVerticalDrag = { change, amount -> change.consume(); total += amount },
                    onDragEnd = { if (total > 48.dp.toPx()) minimize() })
            })) {
                IconButton(onClick = minimize, modifier = Modifier.align(Alignment.CenterStart)) {
                    Icon(Icons.Outlined.KeyboardArrowDown, "Minimize music player", Modifier.size(24.dp), tint = foreground)
                }
                Box(Modifier.align(Alignment.Center).size(32.dp, 4.dp)
                    .background(secondary.copy(alpha = .4f), RoundedCornerShape(4.dp)))
                Box(Modifier.align(Alignment.CenterEnd)) {
                    IconButton(onClick = { showMenu = true }) { Icon(Icons.Outlined.MoreHoriz, "Track actions", tint = foreground) }
                    DropdownMenu(expanded = showMenu, onDismissRequest = { showMenu = false }) {
                        if (onOpenDownloads != null) DropdownMenuItem(text = { Text("Downloads") },
                            onClick = { showMenu = false; onOpenDownloads() })
                        DropdownMenuItem(text = { Text("Track details") },
                            onClick = { showMenu = false; showInfo = true })
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
            Surface(Modifier.size(artworkSize)
                .pointerInput(queueCurrentId) {
                    var total = 0f
                    detectHorizontalDragGestures(
                        onDragStart = { total = 0f },
                        onHorizontalDrag = { change, amount -> change.consume(); total += amount },
                        onDragEnd = {
                            val threshold = 48.dp.toPx()
                            if (total < -threshold && latestCanGoNext) latestNext()
                            else if (total > threshold && latestCanGoPrevious) latestPrevious()
                        }
                    )
                }
                .semantics {
                    customActions = listOf(
                        CustomAccessibilityAction("Previous track") {
                            if (latestCanGoPrevious) latestPrevious()
                            latestCanGoPrevious
                        },
                        CustomAccessibilityAction("Next track") {
                            if (latestCanGoNext) latestNext()
                            latestCanGoNext
                        }
                    )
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
            Spacer(Modifier.height(20.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(title.ifBlank { "Unknown track" }, color = foreground,
                        style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Medium,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    if (artist.isNotBlank()) Text(artist, color = secondary,
                        style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                creatorAction?.invoke()
                if (onSave != null) IconButton(onClick = onSave) {
                    Icon(if (saved) Icons.Filled.Bookmark else Icons.Outlined.BookmarkBorder,
                        if (saved) "Remove from saved music" else "Save music",
                        Modifier.size(22.dp), tint = if (saved) accent else secondary)
                }
            }
            if (playbackError.isNotBlank()) {
                Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(playbackError, Modifier.weight(1f), color = secondary, style = MaterialTheme.typography.bodySmall)
                    if (onRetry != null) TextButton(onClick = onRetry) { Text("Retry") }
                }
            }
            var scrub by remember(queueCurrentId, duration, playbackReady) { mutableStateOf<Float?>(null) }
            val fraction = scrub ?: if (duration > 0) (positionMs.toFloat() / duration).coerceIn(0f, 1f) else 0f
            val shownPosition = scrub?.let { (it * duration).toLong() } ?: positionMs
            Slider(
                value = fraction, enabled = playbackReady && duration > 0,
                onValueChange = { scrub = it },
                onValueChangeFinished = {
                    scrub?.let { onSeek((it * duration).toLong().coerceIn(0L, duration)) }
                    scrub = null
                },
                modifier = Modifier.fillMaxWidth().semantics { contentDescription = "Track position" },
                thumb = {
                    Box(Modifier.size(10.dp).background(if (duration > 0) accent else Color.Transparent, CircleShape))
                },
                track = {
                    Box(Modifier.fillMaxWidth().height(3.dp).background(foreground.copy(alpha = .14f), CircleShape)) {
                        Box(Modifier.fillMaxWidth(fraction).fillMaxHeight().background(accent, CircleShape))
                    }
                }
            )
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(formatMusicTime(shownPosition), color = secondary, style = MaterialTheme.typography.labelSmall)
                Text(if (duration > 0) "-" + formatMusicTime((duration - shownPosition).coerceAtLeast(0L)) else "–:––",
                    color = secondary, style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onShuffleToggle, enabled = playbackReady) {
                    Icon(Icons.Outlined.Shuffle, if (shuffleEnabled) "Shuffle on" else "Shuffle off",
                        Modifier.size(20.dp), tint = if (shuffleEnabled) accent else secondary)
                }
                IconButton(onClick = onPrevious, enabled = canGoPrevious) {
                    Icon(Icons.Outlined.SkipPrevious, "Previous track", Modifier.size(30.dp))
                }
                FilledIconButton(onClick = onPlayPause, enabled = playbackReady,
                    modifier = Modifier.size(60.dp),
                    colors = IconButtonDefaults.filledIconButtonColors(containerColor = foreground,
                        contentColor = colors.background)) {
                    if (isBuffering && playbackError.isBlank()) {
                        CircularProgressIndicator(Modifier.size(24.dp), strokeWidth = 2.dp, color = LocalContentColor.current)
                    } else {
                        Icon(if (isPlaying) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                            if (isPlaying) "Pause" else "Play", Modifier.size(32.dp))
                    }
                }
                IconButton(onClick = onNext, enabled = canGoNext) {
                    Icon(Icons.Outlined.SkipNext, "Next track", Modifier.size(30.dp))
                }
                IconButton(onClick = onRepeatCycle, enabled = playbackReady) {
                    Icon(if (repeatMode == 1) Icons.Outlined.RepeatOne else Icons.Outlined.Repeat,
                        when (repeatMode) { 1 -> "Repeat one"; 2 -> "Repeat all"; else -> "Repeat off" },
                        Modifier.size(20.dp), tint = if (repeatMode != 0) accent else secondary)
                }
            }
            Spacer(Modifier.height(16.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically) {
                if (onLike != null) IconButton(onClick = onLike) {
                    Icon(if (liked) Icons.Filled.ThumbUp else Icons.Outlined.ThumbUp,
                        if (liked) "Unlike" else "Like", Modifier.size(20.dp), tint = if (liked) accent else secondary)
                }
                if (onDislike != null) IconButton(onClick = onDislike) {
                    Icon(if (disliked) Icons.Filled.ThumbDown else Icons.Outlined.ThumbDown,
                        if (disliked) "Remove dislike" else "Dislike", Modifier.size(20.dp),
                        tint = if (disliked) accent else secondary)
                }
                if (onDownload != null) IconButton(onClick = onDownload) {
                    Icon(Icons.Outlined.Download, "Download audio", Modifier.size(21.dp), tint = secondary)
                }
                IconButton(onClick = { showQueue = true }) {
                    Icon(Icons.Outlined.QueueMusic, "Playing next", Modifier.size(22.dp), tint = secondary)
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
    if (showQueue) MusicQueueSheet(
        title = title,
        sessionId = queueSessionId,
        entries = queueItems,
        onSelect = onQueueItemClick,
        onMove = onQueueMove,
        onRemove = onQueueRemove,
        onUndo = onQueueUndo,
        onDismiss = { showQueue = false }
    )
    if (showInfo) AlertDialog(onDismissRequest = { showInfo = false }, title = { Text("Track details") },
        text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title)
            if (artist.isNotBlank()) Text(artist)
            if (album.isNotBlank()) Text(album)
            if (duration > 0L) Text(formatMusicTime(duration))
        } }, confirmButton = { TextButton(onClick = { showInfo = false }) { Text("Done") } })
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun MusicQueueSheet(
    title: String,
    sessionId: String,
    entries: List<MusicOccurrence<PlayerQueueItem>>,
    onSelect: (String) -> Unit,
    onMove: (String, Int) -> Unit,
    onRemove: (String) -> MusicTimeline.Removed<PlayerQueueItem>?,
    onUndo: (MusicTimeline.Removed<PlayerQueueItem>, String) -> Unit,
    onDismiss: () -> Unit
) {
    val latestEntries by rememberUpdatedState(entries)
    val latestMove by rememberUpdatedState(onMove)
    val snackbar = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()
    val listState = rememberLazyListState()
    val rowPx = with(LocalDensity.current) { 68.dp.toPx() }
    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Now playing", style = MaterialTheme.typography.labelMedium)
                    Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.titleMedium)
                }
                IconButton(onClick = onDismiss) { Icon(Icons.Outlined.KeyboardArrowDown, "Close queue") }
            }
            Text("Playing next · ${entries.size}", style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(vertical = 12.dp))
            LazyColumn(state = listState, modifier = Modifier.fillMaxWidth().heightIn(max = 440.dp)) {
                if (entries.isEmpty()) item { Text("Queue is empty.", Modifier.padding(vertical = 12.dp)) }
                items(entries, key = { it.id }) { entry ->
                    val track = entry.track
                    var menu by remember { mutableStateOf(false) }
                    val index = entries.indexOfFirst { it.id == entry.id }
                    Row(Modifier.fillMaxWidth().height(68.dp),
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(Modifier.weight(1f).clickable { onSelect(entry.id) },
                            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Surface(Modifier.size(48.dp), shape = RoundedCornerShape(6.dp),
                                color = MaterialTheme.colorScheme.surfaceVariant) {
                                if (track.thumbnail.isNotBlank()) AsyncImage(track.thumbnail, null,
                                    Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                                else Box(contentAlignment = Alignment.Center) { Icon(Icons.Outlined.MusicNote, null) }
                            }
                            Column(Modifier.weight(1f)) {
                                Text(track.title, maxLines = 1, overflow = TextOverflow.Ellipsis,
                                    style = MaterialTheme.typography.titleSmall)
                                Text(track.artist.ifBlank { track.uploader }, maxLines = 1,
                                    overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        Box(Modifier.size(48.dp).pointerInput(entry.id, rowPx) {
                            var delta = 0f
                            detectDragGesturesAfterLongPress(
                                onDragStart = { delta = 0f },
                                onDrag = { change, amount ->
                                    change.consume()
                                    delta += amount.y
                                    val currentIndex = latestEntries.indexOfFirst { it.id == entry.id }
                                    if (currentIndex >= 0 && kotlin.math.abs(delta) >= rowPx) {
                                        val step = if (delta > 0) 1 else -1
                                        val target = currentIndex + step
                                        if (target in latestEntries.indices) latestMove(entry.id, target)
                                        delta = 0f
                                    }
                                }
                            )
                        }, contentAlignment = Alignment.Center) {
                            Icon(Icons.Outlined.DragHandle, "Hold to reorder")
                        }
                        Box {
                            IconButton(onClick = { menu = true }) { Icon(Icons.Outlined.MoreVert, "Queue actions") }
                            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                                if (index > 0) {
                                    DropdownMenuItem(text = { Text("Play next") }, onClick = { menu = false; onMove(entry.id, 0) })
                                    DropdownMenuItem(text = { Text("Move up") }, onClick = { menu = false; onMove(entry.id, index - 1) })
                                }
                                if (index < entries.lastIndex)
                                    DropdownMenuItem(text = { Text("Move down") }, onClick = { menu = false; onMove(entry.id, index + 1) })
                                DropdownMenuItem(text = { Text("Remove") }, onClick = {
                                    menu = false
                                    val removed = onRemove(entry.id) ?: return@DropdownMenuItem
                                    val selection = sessionId
                                    scope.launch {
                                        if (snackbar.showSnackbar("Removed from queue", actionLabel = "Undo") == SnackbarResult.ActionPerformed)
                                            onUndo(removed, selection)
                                    }
                                })
                            }
                        }
                    }
                }
            }
            SnackbarHost(snackbar)
            Spacer(Modifier.height(16.dp))
        }
    }
}

private fun formatMusicTime(milliseconds: Long): String {
    val total = milliseconds.coerceAtLeast(0L) / 1000L
    return if (total >= 3600L) "%d:%02d:%02d".format(total / 3600, total / 60 % 60, total % 60)
    else "%d:%02d".format(total / 60, total % 60)
}
