package com.inzyhere.universalvideoextractor

import android.app.Activity
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.SkipNext
import androidx.compose.material.icons.outlined.Shuffle
import androidx.compose.material.icons.outlined.Repeat
import androidx.compose.material.icons.outlined.SkipPrevious
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImage
import kotlin.math.max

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
    onSeek: (Long) -> Unit
) {
    val duration = durationMs.coerceAtLeast(0L)
    val activity = LocalContext.current as? Activity
    var scrubPosition by remember(title, duration) { mutableFloatStateOf(positionMs.toFloat()) }
    var pendingSeek by remember(title, duration) { mutableFloatStateOf(positionMs.toFloat()) }
    var isScrubbing by remember(title, duration) { mutableStateOf(false) }

    LaunchedEffect(positionMs, isScrubbing) {
        if (!isScrubbing) scrubPosition = positionMs.coerceIn(0L, max(1L, duration)).toFloat()
    }

    Column(
        modifier = modifier.fillMaxSize()
            .background(Brush.verticalGradient(listOf(MaterialTheme.colorScheme.background, MaterialTheme.colorScheme.background, MaterialTheme.colorScheme.background)))
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 26.dp)
            .padding(top = 34.dp, bottom = 20.dp),
        verticalArrangement = Arrangement.Top
    ) {
        Box(Modifier.fillMaxWidth()) {
            IconButton(
                onClick = { activity?.finish() },
                modifier = Modifier.align(Alignment.CenterStart).size(42.dp)
            ) {
                Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = "Close music player", tint = MaterialTheme.colorScheme.onSurface, modifier = Modifier.size(30.dp))
            }
            Text(
                "NOW PLAYING",
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = .62f),
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.align(Alignment.Center)
            )
        }
        Spacer(Modifier.height(28.dp))
        Surface(
            modifier = Modifier.fillMaxWidth().aspectRatio(1f).heightIn(max = 340.dp),
            shape = RoundedCornerShape(18.dp),
            color = MaterialTheme.colorScheme.surfaceVariant,
            shadowElevation = 18.dp
        ) {
            if (artworkUrl.isNotBlank()) {
                AsyncImage(
                    model = artworkUrl,
                    contentDescription = "Artwork for $title",
                    modifier = Modifier.fillMaxSize(),
                    contentScale = ContentScale.Crop
                )
            } else {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Text("♪", color = MaterialTheme.colorScheme.onSurface.copy(alpha = .72f), style = MaterialTheme.typography.displayLarge)
                }
            }
        }
        Spacer(Modifier.height(30.dp))
        Text(
            title.ifBlank { "Unknown track" },
            color = MaterialTheme.colorScheme.onSurface,
            style = MaterialTheme.typography.titleLarge,
            fontWeight = FontWeight.Bold,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis
        )
        Spacer(Modifier.height(5.dp))
        Text(
            artist.ifBlank { "Unknown artist" },
            color = MaterialTheme.colorScheme.onSurface.copy(alpha = .62f),
            style = MaterialTheme.typography.bodyLarge,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis
        )
        Spacer(Modifier.height(20.dp))
        Slider(
            value = scrubPosition.coerceIn(0f, max(1f, duration.toFloat())),
            onValueChange = {
                isScrubbing = true
                scrubPosition = it
                pendingSeek = it
            },
            onValueChangeFinished = {
                onSeek(pendingSeek.toLong().coerceIn(0L, duration))
                isScrubbing = false
            },
            valueRange = 0f..max(1f, duration.toFloat()),
            enabled = duration > 0L
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(formatMusicTime(scrubPosition.toLong()), color = MaterialTheme.colorScheme.onSurface.copy(alpha = .58f), style = MaterialTheme.typography.labelSmall)
            Text("-${formatMusicTime((duration - scrubPosition.toLong()).coerceAtLeast(0L))}", color = MaterialTheme.colorScheme.onSurface.copy(alpha = .58f), style = MaterialTheme.typography.labelSmall)
        }
        Spacer(Modifier.height(18.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceEvenly,
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onPrevious, enabled = canGoPrevious, modifier = Modifier.size(54.dp)) {
                Icon(Icons.Outlined.SkipPrevious, contentDescription = "Previous track", tint = if (canGoPrevious) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurface.copy(alpha = .25f), modifier = Modifier.size(34.dp))
            }
            Surface(shape = CircleShape, color = MaterialTheme.colorScheme.onSurface, modifier = Modifier.size(76.dp)) {
                IconButton(onClick = onPlayPause, modifier = Modifier.fillMaxSize()) {
                    if (isBuffering) {
                        CircularProgressIndicator(modifier = Modifier.size(28.dp), color = MaterialTheme.colorScheme.onPrimary, strokeWidth = 2.dp)
                    } else {
                        Icon(
                            if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
                            contentDescription = if (isPlaying) "Pause" else "Play",
                            tint = MaterialTheme.colorScheme.onPrimary,
                            modifier = Modifier.size(42.dp)
                        )
                    }
                }
            }
            IconButton(onClick = onNext, enabled = canGoNext, modifier = Modifier.size(54.dp)) {
                Icon(Icons.Outlined.SkipNext, contentDescription = "Next track", tint = if (canGoNext) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurface.copy(alpha = .25f), modifier = Modifier.size(34.dp))
            }
        }
        Spacer(Modifier.height(12.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceEvenly,
            verticalAlignment = Alignment.CenterVertically
        ) {
            IconButton(onClick = onShuffleToggle) {
                Icon(
                    Icons.Outlined.Shuffle,
                    contentDescription = if (shuffleEnabled) "Turn shuffle off" else "Turn shuffle on",
                    tint = if (shuffleEnabled) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurface.copy(alpha = .48f)
                )
            }
            IconButton(onClick = onRepeatCycle) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        Icons.Outlined.Repeat,
                        contentDescription = when (repeatMode) {
                            1 -> "Repeat one"
                            2 -> "Repeat all"
                            else -> "Repeat off"
                        },
                        tint = if (repeatMode == 0) MaterialTheme.colorScheme.onSurface.copy(alpha = .48f) else MaterialTheme.colorScheme.onSurface
                    )
                    if (repeatMode == 1) {
                        Text("1", color = MaterialTheme.colorScheme.onSurface, style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.Bold)
                    }
                }
            }
            Text(
                when (repeatMode) { 1 -> "Repeat one"; 2 -> "Repeat all"; else -> "Repeat off" },
                color = MaterialTheme.colorScheme.onSurface.copy(alpha = .58f),
                style = MaterialTheme.typography.labelSmall
            )
        }
        Spacer(Modifier.height(12.dp))
        if (queueItems.isNotEmpty()) {
            Spacer(Modifier.height(10.dp))
            Text("UP NEXT", color = MaterialTheme.colorScheme.onSurface.copy(alpha = .62f),
                style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold,
                modifier = Modifier.align(Alignment.Start))
            Column(
                Modifier.fillMaxWidth().heightIn(max = 132.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                queueItems.take(3).forEachIndexed { index, item ->
                    Row(
                        Modifier.fillMaxWidth().clickable { onQueueItemClick(index) }
                            .padding(vertical = 3.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Surface(
                            modifier = Modifier.size(38.dp),
                            shape = RoundedCornerShape(6.dp),
                            color = MaterialTheme.colorScheme.surfaceVariant
                        ) {
                            if (item.thumbnail.startsWith("https://") || item.thumbnail.startsWith("http://")) {
                                AsyncImage(model = item.thumbnail, contentDescription = null,
                                    modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                            } else Box(contentAlignment = Alignment.Center) {
                                Text("♪", color = MaterialTheme.colorScheme.onSurface.copy(alpha = .7f))
                            }
                        }
                        Column(Modifier.weight(1f)) {
                            Text(item.title, color = MaterialTheme.colorScheme.onSurface, maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                style = MaterialTheme.typography.bodySmall,
                                fontWeight = FontWeight.Medium)
                            Text(item.artist.ifBlank { item.uploader.ifBlank { item.platform } }, color = MaterialTheme.colorScheme.onSurface.copy(alpha = .5f),
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                                style = MaterialTheme.typography.labelSmall)
                        }
                        Text("${index + 1}", color = MaterialTheme.colorScheme.onSurface.copy(alpha = .42f),
                            style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
        Text(
            "Playing through Mobster",
            color = MaterialTheme.colorScheme.onSurface.copy(alpha = .42f),
            style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.align(Alignment.CenterHorizontally)
        )
    }
}

private fun formatMusicTime(milliseconds: Long): String {
    val totalSeconds = milliseconds.coerceAtLeast(0L) / 1000L
    val hours = totalSeconds / 3600L
    val minutes = (totalSeconds % 3600L) / 60L
    val seconds = totalSeconds % 60L
    return if (hours > 0L) "%d:%02d:%02d".format(hours, minutes, seconds)
    else "%d:%02d".format(minutes, seconds)
}
