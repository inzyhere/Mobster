package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.drawable.BitmapDrawable
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.lazy.itemsIndexed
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalDensity
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.Dispatchers
import coil.request.ImageRequest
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
    queuePast: List<MusicOccurrence<PlayerQueueItem>>,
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
    sourceLabel: String = "",
    localArtwork: android.graphics.Bitmap? = null,
    playbackReady: Boolean = true,
    playbackError: String = "",
    sleepRemainingMs: Long = 0L,
    onSetSleepTimer: (Int) -> Unit,
    onClearSleepTimer: () -> Unit,
    onOpenCreator: (() -> Unit)? = null,
    onShare: (() -> Unit)? = null,
    onRetry: (() -> Unit)? = null,
    liked: Boolean = false,
    disliked: Boolean = false,
    saved: Boolean = false,
    onLike: (() -> Unit)? = null,
    onDislike: (() -> Unit)? = null,
    onSave: (() -> Unit)? = null,
    socialLikes: Long? = null,
    socialComments: DiscussionCommentCounts? = null,
    reactionEnabled: Boolean = true,
    onComments: (() -> Unit)? = null,
    onMinimize: (() -> Unit)? = null,
    headerDrag: Modifier? = null,
    creatorAction: (@Composable () -> Unit)? = null
) {
    VidzapTheme(darkMode = true) {
    val context = LocalContext.current
    val activity = context as? Activity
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
    var showLyrics by remember { mutableStateOf(false) }
    var showInfo by remember { mutableStateOf(false) }
    var showMenu by remember { mutableStateOf(false) }
    var showSleepTimer by remember { mutableStateOf(false) }
    var sampledColor by remember(artworkUrl, localArtwork) { mutableStateOf(localArtwork?.let(::musicCoverTone)) }
    var lyrics by remember(queueCurrentId) { mutableStateOf<List<MobsterLocalLyrics.Line>>(emptyList()) }
    var lyricsError by remember(queueCurrentId) { mutableStateOf("") }
    val latestTrack by rememberUpdatedState(queueCurrentId)
    var pickingTrack by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val lyricsPicker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val pickedFor = pickingTrack
        if (uri != null && latestTrack == pickedFor) scope.launch {
            val imported = withContext(Dispatchers.IO) {
                runCatching {
                    context.contentResolver.openInputStream(uri)?.bufferedReader()?.use { reader ->
                        val buffer = CharArray(2048)
                        val data = StringBuilder()
                        while (true) {
                            val count = reader.read(buffer)
                            if (count < 0) break
                            if (data.length + count > 128_000) error("Lyrics file too large")
                            data.append(buffer, 0, count)
                        }
                        MobsterLocalLyrics.parse(data.toString())
                    }.orEmpty()
                }.getOrDefault(emptyList())
            }
            if (latestTrack == pickedFor) {
                lyrics = imported
                lyricsError = if (imported.isEmpty()) "No readable lyrics in this file" else ""
            }
        }
    }
    val base = colors.background
    val cover = sampledColor ?: colors.surfaceVariant
    val coverBackground = lerp(base, cover, .25f)
    val buttonBackground = colors.surfaceVariant
    val background = Brush.verticalGradient(0f to coverBackground, .6f to base)
    val artwork = remember(artworkUrl, localArtwork) {
        localArtwork ?: artworkUrl.takeIf { it.isNotBlank() }?.let {
            ImageRequest.Builder(context).data(it).allowHardware(false).crossfade(true).build()
        }
    }
    // Queue and lyrics are layers of this player; Back closes the top layer first.
    BackHandler(enabled = showQueue || showLyrics) {
        if (showQueue) showQueue = false else showLyrics = false
    }
    BoxWithConstraints(modifier.fillMaxSize().background(background)) {
        val availableHeight = maxHeight
        val compact = availableHeight < 570.dp
        val narrowActions = maxWidth < 330.dp
        val artworkSize = minOf(maxWidth - 48.dp, if (compact) maxWidth * .76f else maxHeight - 330.dp, 440.dp)
            .coerceAtLeast(80.dp)
        val content = Modifier.widthIn(max = 500.dp).fillMaxSize().align(Alignment.TopCenter)
            .then(if (compact) Modifier.verticalScroll(rememberScrollState()) else Modifier)
            .padding(horizontal = 24.dp)
        Column(content, horizontalAlignment = Alignment.CenterHorizontally) {
            Row(Modifier.fillMaxWidth().height(54.dp).then(headerDrag ?: Modifier.pointerInput(activity) {
                var total = 0f
                detectVerticalDragGestures(onDragStart = { total = 0f },
                    onVerticalDrag = { change, amount -> change.consume(); total += amount },
                    onDragEnd = { if (total > 48.dp.toPx()) minimize() })
            }), verticalAlignment = Alignment.CenterVertically) {
                FilledTonalIconButton(onClick = minimize, modifier = Modifier.size(48.dp),
                    colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = Color.Transparent,
                        contentColor = foreground)) { Icon(Icons.Outlined.KeyboardArrowDown, "Minimize player") }
                Spacer(Modifier.weight(1f))
                // Mobster's native music source is audio-only. Keep contextual actions in the header.
                Box {
                    MusicCompactAction(Icons.Outlined.MoreVert, "Track actions", false, buttonBackground) { showMenu = true }
                    DropdownMenu(expanded = showMenu, onDismissRequest = { showMenu = false }) {
                        if (onSave != null) DropdownMenuItem(text = { Text(if (saved) "Remove from saved" else "Save music") },
                            onClick = { showMenu = false; onSave() })
                        if (onDislike != null) DropdownMenuItem(enabled = reactionEnabled, text = { Text(if (disliked) "Remove dislike" else "Dislike") },
                            onClick = { showMenu = false; onDislike() })
                        if (onDownload != null) DropdownMenuItem(text = { Text("Download audio") },
                            onClick = { showMenu = false; onDownload() })
                        if (onOpenDownloads != null) DropdownMenuItem(text = { Text("Downloads") },
                            onClick = { showMenu = false; onOpenDownloads() })
                        if (creatorAction != null) DropdownMenuItem(text = { Text("Creator") }, onClick = { showMenu = false; showInfo = true })
                        DropdownMenuItem(text = { Text("Track details") }, onClick = { showMenu = false; showInfo = true })
                    }
                }
            }
            Spacer(Modifier.height(if (compact) 12.dp else 26.dp))
            if (!showLyrics) {
                Surface(Modifier.size(artworkSize)
                    .pointerInput(queueCurrentId) {
                        var distance = 0f
                        detectHorizontalDragGestures(onDragStart = { distance = 0f },
                            onHorizontalDrag = { change, amount -> change.consume(); distance += amount },
                            onDragEnd = {
                                if (distance < -48.dp.toPx() && latestCanGoNext) latestNext()
                                else if (distance > 48.dp.toPx() && latestCanGoPrevious) latestPrevious()
                            })
                    }.semantics {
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
                    }, shape = RoundedCornerShape(12.dp), color = buttonBackground) {
                    if (artwork != null) AsyncImage(artwork, "Artwork for $title",
                        Modifier.fillMaxSize(), contentScale = ContentScale.Crop, onSuccess = {
                            val bitmap = (it.result.drawable as? BitmapDrawable)?.bitmap
                            bitmap?.let(::musicCoverTone)?.let { tone -> sampledColor = tone }
                        })
                    else Box(contentAlignment = Alignment.Center) {
                        Icon(Icons.Outlined.MusicNote, null, Modifier.size(70.dp), tint = secondary)
                    }
                }
            } else {
                LyricsArtworkPane(
                    modifier = Modifier.size(artworkSize), lines = lyrics, positionMs = positionMs,
                    foreground = foreground, secondary = secondary, error = lyricsError,
                    onImport = { pickingTrack = queueCurrentId; lyricsPicker.launch(arrayOf("*/*")) }
                )
            }
            Spacer(Modifier.height(16.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                if (showLyrics && artwork != null) AsyncImage(artwork, null,
                    Modifier.size(48.dp).clip(RoundedCornerShape(8.dp)), contentScale = ContentScale.Crop)
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(title.ifBlank { "Unknown track" }, style = MaterialTheme.typography.headlineMedium,
                        color = foreground, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(artist, style = MaterialTheme.typography.bodyMedium, color = secondary,
                        modifier = if (onOpenCreator != null) Modifier.clickable(onClick = onOpenCreator) else Modifier,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                if (onShare != null) MusicCompactAction(Icons.Outlined.Share, "Share source", false, buttonBackground, onShare)
                if (onLike != null) {
                    if (onComments == null) MusicCompactAction(if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                        if (liked) "Unlike" else "Like", liked, buttonBackground, onLike)
                    else MusicSocialAction(if (liked) Icons.Filled.Favorite else Icons.Outlined.FavoriteBorder,
                        if (liked) "Unlike" else "Like", socialLikes?.toString(), liked, reactionEnabled, onLike)
                }
                if (onComments != null) MusicSocialAction(Icons.Outlined.ChatBubbleOutline, "Comments",
                    socialComments?.compactLabel, false, true, onComments)
            }
            if (playbackError.isNotBlank()) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(playbackError, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = secondary)
                    if (onRetry != null) TextButton(onClick = onRetry) { Text("Retry") }
                }
            }
            Spacer(Modifier.height(8.dp))
            var scrub by remember(queueCurrentId, duration, playbackReady) { mutableStateOf<Float?>(null) }
            val fraction = scrub ?: if (duration > 0) (positionMs.toFloat() / duration).coerceIn(0f, 1f) else 0f
            val shownPosition = scrub?.let { (it * duration).toLong() } ?: positionMs
            Slider(value = fraction, enabled = playbackReady && duration > 0,
                onValueChange = { scrub = it },
                onValueChangeFinished = {
                    scrub?.let { onSeek((it * duration).toLong().coerceIn(0L, duration)) }
                    scrub = null
                },
                modifier = Modifier.fillMaxWidth().height(36.dp).semantics { contentDescription = "Track position" },
                thumb = { Box(Modifier.size(3.dp, 12.dp).background(if (duration > 0) foreground else Color.Transparent, RoundedCornerShape(2.dp))) },
                track = {
                    Box(Modifier.fillMaxWidth().height(2.dp).background(foreground.copy(alpha = .24f), CircleShape)) {
                        Box(Modifier.fillMaxWidth(fraction).fillMaxHeight().background(accent, CircleShape))
                    }
                })
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(formatMusicTime(shownPosition), color = secondary, style = MaterialTheme.typography.labelSmall)
                Text(if (duration > 0) formatMusicTime(duration) else "–:––", color = secondary,
                    style = MaterialTheme.typography.labelSmall)
            }
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(20.dp, Alignment.CenterHorizontally),
                verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onPrevious, enabled = canGoPrevious, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Outlined.SkipPrevious, "Previous track", Modifier.size(26.dp))
                }
                FilledTonalIconButton(onClick = onPlayPause, enabled = playbackReady, modifier = Modifier.size(64.dp),
                    colors = IconButtonDefaults.filledTonalIconButtonColors(containerColor = buttonBackground, contentColor = foreground)) {
                    if (isBuffering && playbackError.isBlank()) CircularProgressIndicator(Modifier.size(24.dp),
                        strokeWidth = 2.dp, color = LocalContentColor.current)
                    else Icon(if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                        if (isPlaying) "Pause" else "Play", Modifier.size(28.dp))
                }
                IconButton(onClick = onNext, enabled = canGoNext, modifier = Modifier.size(48.dp)) {
                    Icon(Icons.Outlined.SkipNext, "Next track", Modifier.size(26.dp))
                }
            }
            if (!compact) Spacer(Modifier.weight(1f)) else Spacer(Modifier.height(18.dp))
            Row(Modifier.fillMaxWidth().then(if (narrowActions) Modifier.horizontalScroll(rememberScrollState()) else Modifier),
                horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                MusicCompactAction(Icons.Outlined.Bedtime, "Sleep timer", sleepRemainingMs > 0, buttonBackground) { showSleepTimer = true }
                MusicCompactAction(Icons.Outlined.Shuffle, if (shuffleEnabled) "Shuffle on" else "Shuffle off",
                    shuffleEnabled, buttonBackground, onShuffleToggle)
                MusicCompactAction(Icons.Outlined.Lyrics, if (showLyrics) "Artwork" else "Lyrics",
                    showLyrics, buttonBackground) { showLyrics = !showLyrics }
                MusicCompactAction(if (repeatMode == 1) Icons.Outlined.RepeatOne else Icons.Outlined.Repeat,
                    when (repeatMode) { 1 -> "Repeat one"; 2 -> "Repeat all"; else -> "Repeat off" },
                    repeatMode != 0, buttonBackground, onRepeatCycle)
                if (!narrowActions) Spacer(Modifier.weight(1f)) else Spacer(Modifier.width(4.dp))
                MusicCompactAction(Icons.Outlined.QueueMusic, "Playing next", showQueue, buttonBackground) { showQueue = true }
            }
            if (sleepRemainingMs > 0) Text("Pauses in " + formatMusicTime(sleepRemainingMs),
                color = secondary, style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(top = 4.dp))
            Spacer(Modifier.height(12.dp))
        }
        if (showQueue) ModalBottomSheet(onDismissRequest = { showQueue = false },
            containerColor = colors.background.copy(alpha = .97f), contentColor = foreground) {
            MusicQueuePanel(
                modifier = Modifier.fillMaxWidth().height((availableHeight * .54f).coerceAtLeast(220.dp).coerceAtMost(availableHeight)),
                title = title, artist = artist, artwork = artwork, isPlaying = isPlaying, onPlayPause = onPlayPause,
                sessionId = queueSessionId, currentId = queueCurrentId, past = queuePast, entries = queueItems,
                onSelect = onQueueItemClick, onMove = onQueueMove, onRemove = onQueueRemove, onUndo = onQueueUndo,
                onDismiss = { showQueue = false }
            )
        }
    }
    if (showSleepTimer) ModalBottomSheet(onDismissRequest = { showSleepTimer = false },
        containerColor = colors.background.copy(alpha = .97f), contentColor = foreground) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
            Text("Sleep timer", style = MaterialTheme.typography.titleLarge)
            if (sleepRemainingMs > 0) {
                Text("Pauses in " + formatMusicTime(sleepRemainingMs), style = MaterialTheme.typography.bodyMedium)
                TextButton(onClick = { onClearSleepTimer(); showSleepTimer = false }) { Text("Cancel timer") }
            }
            listOf(5, 15, 30, 45, 60, 120).chunked(3).forEach { row ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    row.forEach { minutes ->
                        FilledTonalButton(onClick = { onSetSleepTimer(minutes); showSleepTimer = false },
                            modifier = Modifier.weight(1f)) { Text("$minutes min") }
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
    if (showInfo) ModalBottomSheet(onDismissRequest = { showInfo = false },
        containerColor = colors.background.copy(alpha = .97f), contentColor = foreground) {
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())
            .padding(horizontal = 20.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Track details", style = MaterialTheme.typography.titleLarge)
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.MusicNote, null, Modifier.size(24.dp))
                Spacer(Modifier.width(16.dp))
                Column(Modifier.weight(1f)) {
                    Text(title, style = MaterialTheme.typography.titleMedium)
                    if (artist.isNotBlank()) Text(artist, style = MaterialTheme.typography.bodyMedium, color = secondary)
                }
            }
            if (album.isNotBlank()) Column(Modifier.padding(start = 40.dp)) {
                Text("Album", style = MaterialTheme.typography.titleMedium)
                Text(album, style = MaterialTheme.typography.bodyMedium, color = secondary)
            }
            if (duration > 0L) Column(Modifier.padding(start = 40.dp)) {
                Text("Duration", style = MaterialTheme.typography.titleMedium)
                Text(formatMusicTime(duration), color = secondary)
            }
            if (sourceLabel.isNotBlank()) Column(Modifier.padding(start = 40.dp)) {
                Text("Source", style = MaterialTheme.typography.titleMedium)
                Text(sourceLabel, color = secondary)
            }
            creatorAction?.invoke()
            if (onVolumeChange != null) {
                Text("Volume")
                Slider(value = volume.coerceIn(0f, 1f), onValueChange = onVolumeChange)
            }
            TextButton(onClick = { showInfo = false }, modifier = Modifier.align(Alignment.End)) { Text("Done") }
        }
    }
    }
}

/** Full-player engagement only. The floating mini-player is unchanged. */
@Composable
private fun MusicSocialAction(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String,
                              count: String?, selected: Boolean, enabled: Boolean, onClick: () -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.width(48.dp)) {
        IconButton(onClick = onClick, enabled = enabled, modifier = Modifier.size(48.dp)) {
            Icon(icon, contentDescription = if (count == null) label else "$label · $count",
                tint = if (selected) MaterialTheme.colorScheme.primary else LocalContentColor.current,
                modifier = Modifier.size(23.dp))
        }
        count?.let { Text(it, color = MaterialTheme.colorScheme.onSurfaceVariant,
            style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis) }
    }
}

@Composable
private fun MusicCompactAction(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String,
                               selected: Boolean, background: Color, onClick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Surface(onClick = onClick, modifier = Modifier.size(48.dp), shape = RoundedCornerShape(12.dp),
        color = if (selected) background else Color.Transparent,
        contentColor = if (selected) colors.primary else colors.onBackground) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { Icon(icon, label, Modifier.size(23.dp)) }
    }
}

internal fun musicCoverTone(bitmap: Bitmap): Color? = runCatching {
    var r = 0L; var g = 0L; var b = 0L; var n = 0
    for (y in 0..5) for (x in 0..5) {
        val pixel = bitmap.getPixel((x * (bitmap.width - 1)) / 5, (y * (bitmap.height - 1)) / 5)
        r += android.graphics.Color.red(pixel); g += android.graphics.Color.green(pixel)
        b += android.graphics.Color.blue(pixel); n++
    }
    Color(android.graphics.Color.rgb((r/n).toInt(), (g/n).toInt(), (b/n).toInt()))
}.getOrNull()

@Composable
private fun LyricsArtworkPane(modifier: Modifier, lines: List<MobsterLocalLyrics.Line>, positionMs: Long,
                             foreground: Color, secondary: Color, error: String, onImport: () -> Unit) {
    if (lines.isEmpty()) {
        Box(modifier, contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text(if (error.isBlank()) "No lyrics for this track" else error, color = secondary)
                TextButton(onClick = onImport) { Text("Open lyrics file") }
            }
        }
        return
    }
    val list = rememberLazyListState()
    val active = MobsterLocalLyrics.activeIndex(lines, positionMs)
    var follow by remember(lines) { mutableStateOf(true) }
    LaunchedEffect(active, follow) {
        if (follow && active >= 0) list.animateScrollToItem(active)
    }
    Column(modifier) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            if (lines.any { it.atMs != null }) TextButton(onClick = { follow = !follow }) {
                Text(if (follow) "Auto scroll on" else "Auto scroll off")
            }
            IconButton(onClick = onImport) { Icon(Icons.Outlined.MoreHoriz, "Choose lyrics file") }
        }
        LazyColumn(state = list, modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(14.dp), contentPadding = PaddingValues(vertical = 24.dp)) {
            itemsIndexed(lines) { index, line ->
                val emphasized = active < 0 || index == active
                Text(line.text, modifier = Modifier.fillMaxWidth(),
                    color = if (emphasized) foreground else secondary.copy(alpha = .7f),
                    style = MaterialTheme.typography.headlineSmall.copy(fontSize = 24.sp),
                    fontWeight = if (emphasized) FontWeight.Bold else FontWeight.Medium)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun MusicQueuePanel(
    modifier: Modifier,
    title: String,
    artist: String,
    artwork: Any?,
    isPlaying: Boolean,
    onPlayPause: () -> Unit,
    sessionId: String,
    currentId: String,
    past: List<MusicOccurrence<PlayerQueueItem>>,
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
    LaunchedEffect(currentId) {
        if (!listState.isScrollInProgress) listState.scrollToItem(past.size)
    }
    val rowPx = with(LocalDensity.current) { 68.dp.toPx() }
    Column(modifier.padding(horizontal = 20.dp)) {
            Text("Playing next", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            Row(Modifier.fillMaxWidth().height(60.dp).pointerInput(sessionId) {
                var distance = 0f
                detectVerticalDragGestures(onDragStart = { distance = 0f },
                    onVerticalDrag = { change, delta -> change.consume(); distance += delta },
                    onDragEnd = { if (distance > 48.dp.toPx()) onDismiss() })
            }, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                if (artwork != null) AsyncImage(artwork, null, Modifier.size(44.dp).clip(RoundedCornerShape(8.dp)),
                    contentScale = ContentScale.Crop)
                Column(Modifier.weight(1f)) {
                    Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
                    Text(artist, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                }
                IconButton(onClick = onPlayPause) { Icon(if (isPlaying) Icons.Filled.Pause else Icons.Filled.PlayArrow,
                    if (isPlaying) "Pause" else "Play") }
                IconButton(onClick = onDismiss) { Icon(Icons.Outlined.KeyboardArrowDown, "Close queue") }
            }
            LazyColumn(state = listState, modifier = Modifier.fillMaxWidth().weight(1f)) {
                items(past, key = { it.id }) { entry ->
                    Row(Modifier.fillMaxWidth().height(60.dp).clickable { onSelect(entry.id) },
                        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Icon(Icons.Outlined.History, "Previously played", tint = MaterialTheme.colorScheme.onSurfaceVariant)
                        Column(Modifier.weight(1f)) {
                            Text(entry.track.title, maxLines = 1, overflow = TextOverflow.Ellipsis,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Text(entry.track.artist.ifBlank { entry.track.uploader }, maxLines = 1, overflow = TextOverflow.Ellipsis,
                                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                item(key = "current-queue-item") {
                    Surface(color = MaterialTheme.colorScheme.surfaceVariant, shape = RoundedCornerShape(12.dp)) {
                        Row(Modifier.fillMaxWidth().padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Outlined.Equalizer, "Now playing", tint = MaterialTheme.colorScheme.primary)
                            Spacer(Modifier.width(12.dp))
                            Column { Text(title, fontWeight = FontWeight.SemiBold); Text(artist, style = MaterialTheme.typography.bodySmall) }
                        }
                    }
                    Text("Upcoming · ${entries.size}", style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.padding(vertical = 12.dp))
                }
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

private fun formatMusicTime(milliseconds: Long): String {
    val total = milliseconds.coerceAtLeast(0L) / 1000L
    return if (total >= 3600L) "%d:%02d:%02d".format(total / 3600, total / 60 % 60, total % 60)
    else "%d:%02d".format(total / 60, total % 60)
}
