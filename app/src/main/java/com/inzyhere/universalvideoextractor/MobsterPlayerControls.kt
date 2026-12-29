package com.inzyhere.universalvideoextractor

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Forward10
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.SkipNext
import androidx.compose.material.icons.outlined.Fullscreen
import androidx.compose.material.icons.outlined.FullscreenExit
import androidx.compose.material.icons.outlined.ClosedCaption
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.Pause
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Replay10
import com.inzyhere.universalvideoextractor.MobsterArtworkIcon as Icon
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
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import kotlinx.coroutines.delay
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.semantics.Role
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
    if (controlsVisible && (showCaptions || showPlayerMenu)) {
        Row(
            modifier,
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (showCaptions) IconButton(onClick = onToggleCaptions) {
                Icon(
                    Icons.Outlined.ClosedCaption,
                    contentDescription = if (captionsEnabled) "Turn captions off" else "Turn captions on",
                    tint = if (captionsEnabled) MaterialTheme.colorScheme.primary else Color.White,
                    modifier = Modifier.size(24.dp)
                )
            }
            if (showPlayerMenu) {
                Box {
                    IconButton(onClick = {
                        onOpenMenu()
                        menuExpanded = true
                    }) {
                        Icon(
                            Icons.Outlined.Settings,
                            contentDescription = "Player settings",
                            tint = Color.White
                        )
                    }
                }
            }
        }
    }
    LaunchedEffect(showPlayerMenu) {
        if (!showPlayerMenu) menuExpanded = false
    }
    if (menuExpanded && showPlayerMenu) ModalBottomSheet(onDismissRequest = { menuExpanded = false },
        containerColor = MaterialTheme.colorScheme.background.copy(alpha = .97f),
        contentColor = MaterialTheme.colorScheme.onBackground) {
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
    LaunchedEffect(isFullscreen, state.visible, state.timerKey(), isPlaying, autoHideDelayMs, holdVisible) {
        if (!holdVisible && state.visible && isPlaying) {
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
    isLive: Boolean = false,
    seekEnabled: Boolean = true,
    onScrubbingChanged: (Boolean) -> Unit = {},
    onBackOrMinimize: (() -> Unit)? = null,
    onNext: (() -> Unit)? = null
) {
    Box(modifier) {
        if (controlsVisible) {
            Box(Modifier.align(Alignment.TopCenter).fillMaxWidth().height(76.dp)
                .background(Brush.verticalGradient(listOf(Color.Black.copy(alpha = .62f), Color.Transparent))))
            Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(96.dp)
                .background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = .68f)))))
            if (onBackOrMinimize != null || (isFullscreen && mediaTitle.isNotBlank())) {
                Row(Modifier.align(Alignment.TopStart).then(if (isFullscreen) Modifier else Modifier.statusBarsPadding()).padding(end = 106.dp, top = 4.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    if (onBackOrMinimize != null) IconButton(onClick = onBackOrMinimize) {
                        Icon(Icons.Outlined.KeyboardArrowDown,
                            if (isFullscreen) "Exit fullscreen" else "Minimize player",
                            tint = Color.White)
                    }
                    if (isFullscreen && mediaTitle.isNotBlank()) Text(mediaTitle,
                        color = Color.White, maxLines = 2, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Medium)
                }
            }
        }

        val seekFeedback = playbackFeedback == "seek_forward" ||
            playbackFeedback == "seek_backward" || gestureFeedback.endsWith("⏩⏩") || gestureFeedback.endsWith("⏪⏪")
        AnimatedVisibility(
            visible = controlsVisible && seekFeedback,
            modifier = Modifier.align(if (gestureFeedback.contains("⏩") || playbackFeedback == "seek_forward")
                Alignment.CenterEnd else Alignment.CenterStart).padding(horizontal = 16.dp),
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
                    gestureFeedback.substringBefore(' ').takeIf { it.endsWith("s") } ?: "10s",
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
        } else if (controlsVisible && gestureFeedback.isNotBlank() && !seekFeedback) {
            Text(
                gestureFeedback,
                Modifier.align(Alignment.Center)
                    .background(Color.Black.copy(alpha = .55f), RoundedCornerShape(12.dp))
                    .padding(horizontal = 14.dp, vertical = 8.dp),
                color = Color.White
            )
        }

        if (controlsVisible && !seekFeedback && !simpleFeedback && gestureFeedback.isBlank()) {
            Row(Modifier.align(Alignment.Center), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                if (onNext != null) Spacer(Modifier.size(48.dp))
                MobsterPlayerCenterButton(isPlaying = isPlaying, onClick = onPlayPause)
                if (onNext != null) IconButton(onClick = onNext,
                    modifier = Modifier.size(48.dp).background(Color.Black.copy(alpha = .42f), CircleShape)) {
                    Icon(Icons.Outlined.SkipNext, "Next video", tint = Color.White)
                }
            }
        }

        if (controlsVisible && showFullscreenButton) {
            IconButton(
                onClick = onToggleFullscreen,
                modifier = Modifier.align(Alignment.BottomEnd).padding(end = 4.dp, bottom = 48.dp)
            ) {
                Icon(
                    if (isFullscreen) Icons.Outlined.FullscreenExit else Icons.Outlined.Fullscreen,
                    contentDescription = if (isFullscreen) "Exit fullscreen" else "Enter fullscreen",
                    tint = Color.White,
                    modifier = Modifier.size(24.dp)
                )
            }
        }

        if (controlsVisible) {
            MobsterSlimSeekBar(
                positionMs = positionMs,
                durationMs = durationMs,
                onSeek = onSeek,
                deferUntilRelease = true,
                seekEnabled = seekEnabled,
                isLive = isLive,
                onScrubbingChanged = onScrubbingChanged,
                modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth()
                    .padding(horizontal = 10.dp, vertical = 4.dp)
            )
        }
    }
}

/** Inline restricted-media presentation uses the same player chrome as Watch.
 * Horizontal drags are left to the carousel; only taps and the seek strip are
 * consumed here. No playlist or fullscreen action is invented for an attachment. */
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
                        latestSeek(mobsterSeekTarget(latestPosition, latestDuration,
                            if (forward) 10_000L else -10_000L))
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
    deferUntilRelease: Boolean = false,
    seekEnabled: Boolean = true,
    isLive: Boolean = durationMs <= 0L,
    onScrubbingChanged: (Boolean) -> Unit = {}
) {
    val latestSeek by rememberUpdatedState(onSeek)
    val latestScrubbing by rememberUpdatedState(onScrubbingChanged)
    var preview by remember(durationMs, seekEnabled) { mutableStateOf<Long?>(null) }
    var showRemaining by remember { mutableStateOf(true) }
    val shownPosition = preview ?: positionMs
    val progress = if (durationMs > 0L) (shownPosition.toDouble() / durationMs).toFloat().coerceIn(0f, 1f) else 0f
    val canSeek = seekEnabled && durationMs > 0L
    val accessibility = if (canSeek) Modifier.semantics {
        progressBarRangeInfo = ProgressBarRangeInfo(progress, 0f..1f)
        setProgress { fraction -> latestSeek(mobsterSeekFraction(fraction, durationMs)); true }
    } else Modifier
    Column(modifier) {
        Row(Modifier.fillMaxWidth().padding(horizontal = 3.dp),
            horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text(formatPlayerTime(shownPosition), color = Color.White, style = MaterialTheme.typography.labelMedium)
            if (!isLive && durationMs > 0) Text(
                if (showRemaining) "-${formatPlayerTime((durationMs - shownPosition).coerceAtLeast(0L))}" else formatPlayerTime(durationMs),
                modifier = Modifier.clickable(role = Role.Button) { showRemaining = !showRemaining }.padding(horizontal = 4.dp, vertical = 4.dp),
                color = Color.White, style = MaterialTheme.typography.labelMedium)
            else Text(if (isLive) "LIVE" else "—", color = Color.White, style = MaterialTheme.typography.labelSmall)
        }
        Box(Modifier.fillMaxWidth().height(48.dp)
            .then(accessibility).pointerInput(durationMs, canSeek, deferUntilRelease) {
                if (canSeek) awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    val width = size.width.toFloat()
                    if (width <= 0f) return@awaitEachGesture
                    var target = mobsterSeekFraction(down.position.x / width, durationMs)
                    var previousX = down.position.x
                    var completed = false
                    fun show(value: Long) { if (deferUntilRelease) preview = value else latestSeek(value) }
                    try {
                        if (deferUntilRelease) latestScrubbing(true)
                        show(target)
                        down.consume()
                        while (true) {
                            val event = awaitPointerEvent()
                            if (event.changes.count { it.pressed } > 1) break
                            val change = event.changes.firstOrNull { it.id == down.id } ?: break
                            if (change.isConsumed) break
                            // Lifting above the track makes horizontal movement finer.
                            // No invented frame thumbnails: actual time is previewed until release.
                            val liftDp = (down.position.y - change.position.y) / density
                            target = if (deferUntilRelease) mobsterFineSeek(target, change.position.x - previousX,
                                width, durationMs, liftDp)
                            else mobsterSeekFraction(change.position.x / width, durationMs)
                            previousX = change.position.x
                            show(target)
                            change.consume()
                            if (!change.pressed) { completed = true; break }
                        }
                        if (completed && deferUntilRelease) latestSeek(target)
                    } finally {
                        preview = null
                        if (deferUntilRelease) latestScrubbing(false)
                    }
                }
            }) {
            Box(Modifier.align(Alignment.CenterStart).fillMaxWidth().height(3.dp).background(Color.White.copy(alpha = .32f)))
            Box(Modifier.align(Alignment.CenterStart).fillMaxWidth(progress).height(3.dp)
                .background(if (deferUntilRelease) MobsterPalette.BrandRed else Color.White))
            Box(Modifier.align(Alignment.CenterStart).fillMaxWidth(progress).height(12.dp)) {
                Box(Modifier.align(Alignment.CenterEnd).size(if (preview != null) 12.dp else 8.dp)
                    .background(if (deferUntilRelease) MobsterPalette.BrandRed else Color.White, CircleShape))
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
