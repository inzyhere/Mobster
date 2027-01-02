package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Forward10
import androidx.compose.material.icons.outlined.Fullscreen
import androidx.compose.material.icons.outlined.FullscreenExit
import androidx.compose.material.icons.outlined.ClosedCaption
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Replay10
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import kotlinx.coroutines.delay
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * Shared caption and overflow-action row. Provider-specific menu items are
 * supplied by the playback adapter, while placement and interaction stay common.
 */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterPlayerTopActions(
    controlsVisible: Boolean,
    captionsEnabled: Boolean,
    showPlayerMenu: Boolean,
    onToggleCaptions: () -> Unit,
    onOpenMenu: () -> Unit,
    modifier: Modifier = Modifier,
    showCaptions: Boolean = true,
    menuContent: @Composable (closeMenu: () -> Unit) -> Unit
) {
    var menuExpanded by remember { mutableStateOf(false) }
    if (controlsVisible) {
        Row(
            modifier,
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (showCaptions) IconButton(onClick = onToggleCaptions) {
                Icon(
                    Icons.Outlined.ClosedCaption,
                    contentDescription = if (captionsEnabled) "Turn captions off" else "Turn captions on",
                    tint = if (captionsEnabled) MaterialTheme.colorScheme.primary else Color.White,
                    modifier = Modifier.size(20.dp)
                )
            }
            if (showPlayerMenu) {
                Box {
                    IconButton(onClick = {
                        onOpenMenu()
                        menuExpanded = true
                    }) {
                        Icon(
                            Icons.Outlined.MoreVert,
                            contentDescription = "More player actions",
                            tint = Color.White
                        )
                    }
                }
            }
        }
    }
    if (menuExpanded) ModalBottomSheet(onDismissRequest = { menuExpanded = false }) {
        menuContent { menuExpanded = false }
    }
}

/**
 * One visibility timer and interaction-reset contract for every Mobster player.
 * The playback adapter only reports play state and calls reveal() on interaction.
 */
@Stable
internal class MobsterPlayerControlsVisibilityState(initiallyVisible: Boolean) {
    var visible by mutableStateOf(initiallyVisible)
        private set
    private var interactionVersion by mutableIntStateOf(0)

    fun reveal() {
        visible = true
        interactionVersion += 1
    }

    fun hide() {
        visible = false
    }

    internal fun timerKey(): Int = interactionVersion
}

@Composable
internal fun rememberMobsterPlayerControlsVisibility(
    playerKey: Any?,
    isPlaying: Boolean,
    isFullscreen: Boolean,
    autoHideDelayMs: Long = 3_000L,
    initiallyVisible: Boolean = true,
    holdVisible: Boolean = false
): MobsterPlayerControlsVisibilityState {
    val state = remember(playerKey, initiallyVisible) { MobsterPlayerControlsVisibilityState(initiallyVisible) }
    LaunchedEffect(isFullscreen) {
        if (initiallyVisible || isFullscreen) state.reveal()
    }
    LaunchedEffect(isPlaying) {
        if (!isPlaying) state.reveal()
    }
    LaunchedEffect(holdVisible) { if (holdVisible) state.reveal() }
    LaunchedEffect(isFullscreen, state.visible, state.timerKey(), isPlaying, autoHideDelayMs, holdVisible) {
        if (state.visible && isPlaying && !holdVisible) {
            delay(autoHideDelayMs)
            state.hide()
        }
    }
    return state
}

/**
 * Shared Mobster playback chrome. Playback adapters own transport operations;
 * this component owns the common title, play/pause, seek and fullscreen UI.
 */
@Composable
internal fun MobsterPlayerChrome(
    mediaTitle: String,
    isFullscreen: Boolean,
    controlsVisible: Boolean,
    isPlaying: Boolean,
    positionMs: Long,
    durationMs: Long,
    playbackFeedback: String = "",
    gestureFeedback: String = "",
    showFullscreenButton: Boolean = true,
    onPlayPause: () -> Unit,
    onToggleFullscreen: () -> Unit,
    onSeek: (Long) -> Unit,
    modifier: Modifier = Modifier,
    seekEnabled: Boolean = true,
    onScrubbingChanged: (Boolean) -> Unit = {}
) {
    Box(modifier) {
        if (isFullscreen && controlsVisible && mediaTitle.isNotBlank()) {
            Surface(
                modifier = Modifier.align(Alignment.TopStart).padding(start = 12.dp, end = 112.dp, top = 12.dp),
                color = Color.Black.copy(alpha = .68f),
                contentColor = Color.White,
                shape = RoundedCornerShape(8.dp)
            ) {
                Text(
                    mediaTitle,
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.Medium,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis
                )
            }
        }

        val seekFeedback = playbackFeedback == "seek_forward" ||
            playbackFeedback == "seek_backward" || gestureFeedback.startsWith("10s")
        AnimatedVisibility(
            visible = controlsVisible && seekFeedback,
            modifier = Modifier.align(Alignment.Center),
            enter = fadeIn() + scaleIn(initialScale = .65f),
            exit = fadeOut() + scaleOut(targetScale = .8f)
        ) {
            Row(
                Modifier.background(Color.Black.copy(alpha = .62f), RoundedCornerShape(24.dp))
                    .padding(horizontal = 22.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Icon(
                    if (playbackFeedback == "seek_forward" || gestureFeedback.contains("⏩"))
                        Icons.Outlined.Forward10 else Icons.Outlined.Replay10,
                    contentDescription = null,
                    tint = Color.White,
                    modifier = Modifier.size(34.dp)
                )
                Text(
                    "10s",
                    color = Color.White,
                    style = MaterialTheme.typography.titleLarge,
                    fontWeight = FontWeight.Medium
                )
            }
        }

        val simpleFeedback = playbackFeedback == "play" || playbackFeedback == "pause"
        if (controlsVisible && simpleFeedback) {
            Box(
                Modifier.align(Alignment.Center).size(56.dp)
                    .background(Color.Black.copy(alpha = .58f), CircleShape),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    if (playbackFeedback == "play") Icons.Outlined.PlayArrow else Icons.Outlined.Pause,
                    contentDescription = null,
                    tint = Color.White,
                    modifier = Modifier.size(30.dp)
                )
            }
        } else if (controlsVisible && gestureFeedback.isNotBlank() && !gestureFeedback.startsWith("10s")) {
            Text(
                gestureFeedback,
                Modifier.align(Alignment.Center)
                    .background(Color.Black.copy(alpha = .55f), RoundedCornerShape(12.dp))
                    .padding(horizontal = 14.dp, vertical = 8.dp),
                color = Color.White
            )
        }

        if (controlsVisible && !seekFeedback && !simpleFeedback && gestureFeedback.isBlank()) {
            MobsterPlayerCenterButton(
                isPlaying = isPlaying,
                onClick = onPlayPause,
                modifier = Modifier.align(Alignment.Center)
            )
        }

        if (controlsVisible && showFullscreenButton) {
            IconButton(
                onClick = onToggleFullscreen,
                modifier = Modifier.align(Alignment.BottomEnd).padding(end = 8.dp, bottom = 30.dp)
            ) {
                Icon(
                    if (isFullscreen) Icons.Outlined.FullscreenExit else Icons.Outlined.Fullscreen,
                    contentDescription = if (isFullscreen) "Exit fullscreen" else "Enter fullscreen",
                    tint = Color.White,
                    modifier = Modifier.size(20.dp)
                )
            }
        }

        if (controlsVisible && seekEnabled) {
            MobsterSlimSeekBar(
                positionMs = positionMs,
                durationMs = durationMs,
                onSeek = onSeek,
                onScrubbingChanged = onScrubbingChanged,
                modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                    .padding(horizontal = 8.dp, vertical = 4.dp)
            )
        }
    }
}

@Composable
internal fun MobsterInlinePlayerControls(
    mediaKey: Any?,
    isPlaying: Boolean,
    positionMs: Long,
    durationMs: Long,
    seekEnabled: Boolean,
    buffering: Boolean,
    onPlayPause: () -> Unit,
    onSeek: (Long) -> Unit,
    modifier: Modifier = Modifier,
    topActions: @Composable BoxScope.(visible: Boolean, reveal: () -> Unit) -> Unit = { _, _ -> }
) {
    var scrubbing by remember(mediaKey) { mutableStateOf(false) }
    var feedback by remember(mediaKey) { mutableStateOf("") }
    var feedbackVersion by remember(mediaKey) { mutableIntStateOf(0) }
    val visibility = rememberMobsterPlayerControlsVisibility(mediaKey, isPlaying, false,
        holdVisible = buffering || scrubbing)
    val latestPosition by rememberUpdatedState(positionMs)
    val latestDuration by rememberUpdatedState(durationMs)
    val latestSeekEnabled by rememberUpdatedState(seekEnabled)
    val latestSeek by rememberUpdatedState(onSeek)
    LaunchedEffect(feedbackVersion) {
        if (feedback.isNotBlank()) { delay(700); feedback = "" }
    }
    Box(modifier) {
        Box(Modifier.fillMaxSize().pointerInput(mediaKey) {
            detectTapGestures(
                onTap = { if (visibility.visible) visibility.hide() else visibility.reveal() },
                onDoubleTap = { point ->
                    visibility.reveal()
                    if (latestSeekEnabled && latestDuration > 0L) {
                        val forward = point.x >= size.width / 2f
                        latestSeek((latestPosition + (if (forward) 10_000L else -10_000L)).coerceIn(0L, latestDuration))
                        feedback = if (forward) "10s ⏩⏩" else "10s ⏪⏪"
                        feedbackVersion++
                    }
                }
            )
        })
        MobsterPlayerChrome(mediaTitle = "", isFullscreen = false,
            controlsVisible = visibility.visible, isPlaying = isPlaying,
            positionMs = positionMs, durationMs = durationMs,
            gestureFeedback = feedback, showFullscreenButton = false,
            onPlayPause = { visibility.reveal(); onPlayPause() },
            onToggleFullscreen = {}, onSeek = { visibility.reveal(); onSeek(it) },
            seekEnabled = seekEnabled, onScrubbingChanged = { scrubbing = it },
            modifier = Modifier.fillMaxSize())
        topActions(visibility.visible, visibility::reveal)
    }
}

/** The same center play/pause control is used by full-screen video and Shorts. */
@Composable
internal fun MobsterPlayerCenterButton(
    isPlaying: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    buttonSize: Dp = 56.dp,
    iconSize: Dp = 30.dp,
    backgroundAlpha: Float = .55f
) {
    IconButton(
        onClick = onClick,
        modifier = modifier.size(buttonSize)
            .background(Color.Black.copy(alpha = backgroundAlpha), CircleShape)
    ) {
        Icon(
            if (isPlaying) Icons.Outlined.Pause else Icons.Outlined.PlayArrow,
            contentDescription = if (isPlaying) "Pause" else "Play",
            tint = Color.White,
            modifier = Modifier.size(iconSize)
        )
    }
}

@Composable
internal fun MobsterSlimSeekBar(
    positionMs: Long,
    durationMs: Long,
    onSeek: (Long) -> Unit,
    modifier: Modifier = Modifier,
    seekEnabled: Boolean = true,
    onScrubbingChanged: (Boolean) -> Unit = {}
) {
    val progress = if (durationMs > 0L) {
        (positionMs.toFloat() / durationMs.toFloat()).coerceIn(0f, 1f)
    } else 0f
    Column(
        modifier = modifier.pointerInput(durationMs, seekEnabled) {
            if (durationMs > 0L && seekEnabled) {
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    fun update(x: Float) {
                        if (size.width > 0) {
                            onSeek((x / size.width).coerceIn(0f, 1f).times(durationMs).toLong())
                        }
                    }
                    onScrubbingChanged(true)
                    try {
                        update(down.position.x)
                        down.consume()
                        var change = awaitPointerEvent().changes.firstOrNull { it.id == down.id }
                        while (change?.pressed == true) {
                            update(change.position.x)
                            change.consume()
                            change = awaitPointerEvent().changes.firstOrNull { it.id == down.id }
                        }
                    } finally { onScrubbingChanged(false) }
                }
            }
        }
    ) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 3.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                formatPlayerTime(positionMs),
                color = Color.White,
                style = MaterialTheme.typography.labelSmall
            )
            Text(
                if (durationMs > 0L) "-${formatPlayerTime((durationMs - positionMs).coerceAtLeast(0L))}" else "LIVE",
                color = Color.White,
                style = MaterialTheme.typography.labelSmall
            )
        }
        Box(Modifier.fillMaxWidth().height(18.dp)) {
            Box(
                Modifier.align(Alignment.CenterStart).fillMaxWidth()
                    .height(2.dp).background(Color.White.copy(alpha = .32f))
            )
            Box(
                Modifier.align(Alignment.CenterStart).fillMaxWidth(progress)
                    .height(2.5.dp).background(Color.White)
            )
            Box(Modifier.align(Alignment.CenterStart).fillMaxWidth(progress).height(10.dp)) {
                Box(
                    Modifier.align(Alignment.CenterEnd).size(5.dp)
                        .background(Color.White, CircleShape)
                )
            }
        }
    }
}

private fun formatPlayerTime(milliseconds: Long): String {
    val totalSeconds = milliseconds.coerceAtLeast(0L) / 1000L
    val hours = totalSeconds / 3600L
    val minutes = (totalSeconds % 3600L) / 60L
    val seconds = totalSeconds % 60L
    return if (hours > 0L) "%d:%02d:%02d".format(hours, minutes, seconds)
    else "%d:%02d".format(minutes, seconds)
}
