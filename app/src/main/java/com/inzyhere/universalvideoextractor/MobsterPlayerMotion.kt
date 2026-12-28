package com.inzyhere.universalvideoextractor

import androidx.compose.animation.core.animate
import androidx.compose.animation.core.spring
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import kotlinx.coroutines.CoroutineScope
import androidx.compose.ui.input.pointer.util.VelocityTracker
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * A single normalized progress coordinate for audio and video. Finger deltas are applied directly; only settling uses an animation.
 * 0 = compact, 1 = expanded. No playback commands belong in this state.
 */
internal class MobsterPlayerMotion(initiallyExpanded: Boolean, private val scope: CoroutineScope) {
    var progress by mutableFloatStateOf(if (initiallyExpanded) 1f else 0f)
        private set
    private var origin = progress
    var dragging by mutableStateOf(false)
        private set
    val dragStartedExpanded: Boolean get() = origin >= .5f
    private var animation: Job? = null
    private var disposed = false
    var downwardOverdrag by mutableFloatStateOf(0f)
        private set

    fun begin() {
        if (disposed) return
        animation?.cancel()
        origin = progress
        dragging = true
    }
    fun drag(deltaY: Float, travelPx: Float) {
        if (disposed) return
        val next = mobsterDragPosition(progress, downwardOverdrag, deltaY, travelPx)
        progress = next.progress
        downwardOverdrag = next.overdragPx
    }
    fun settle(expanded: Boolean, after: () -> Unit = {}) {
        if (disposed) return
        animation?.cancel()
        dragging = false
        animation = scope.launch {
            val target = if (expanded) 1f else 0f
            val start = progress
            val overdrag = downwardOverdrag
            animate(0f, 1f, animationSpec = spring(dampingRatio = 0.9f, stiffness = 420f)) { fraction, _ ->
                val f = fraction.coerceIn(0f, 1f)
                progress = start + (target - start) * f
                downwardOverdrag = overdrag * (1f - f)
            }
            progress = target
            downwardOverdrag = 0f
            after()
        }
    }
    /** Provider fullscreen may rotate the window immediately; settle before
     * geometry changes so its existing viewport cannot collapse below minimum. */
    fun snapExpanded() {
        if (disposed) return
        animation?.cancel()
        animation = null
        dragging = false
        origin = 1f
        progress = 1f
        downwardOverdrag = 0f
    }

    fun end(dismissDistancePx: Float, onDismiss: (() -> Unit)? = null, onCollapsed: (() -> Unit)? = null, velocityDp: Float = 0f) {
        if (disposed) return
        if (onDismiss != null && mobsterShouldDismiss(origin, progress, downwardOverdrag, dismissDistancePx, velocityDp)) {
            animation?.cancel()
            dragging = false
            animation = scope.launch {
                val start = downwardOverdrag
                animate(start, start + dismissDistancePx * 1.5f,
                    animationSpec = spring(dampingRatio = 1f, stiffness = 500f)) { value, _ ->
                    downwardOverdrag = value
                }
                onDismiss()
                downwardOverdrag = 0f
            }
            return
        }
        val expanded = mobsterExpandedAfterDrag(origin, progress, velocityDp)
        if (expanded) {
            settle(true)
        } else {
            settle(false, onCollapsed ?: {})
        }
    }
    fun cancel() = settle(origin >= .5f)
    fun dispose() {
        disposed = true
        animation?.cancel()
        animation = null
    }
}

internal data class MobsterDragPosition(val progress: Float, val overdragPx: Float)

/** A single signed travel coordinate keeps reversing a compact overdrag continuous. */
internal fun mobsterDragPosition(
    progress: Float, overdragPx: Float, deltaY: Float, travelPx: Float
): MobsterDragPosition {
    if (travelPx <= 0f || !travelPx.isFinite() || !deltaY.isFinite())
        return MobsterDragPosition(progress, overdragPx)
    val positionPx = (progress * travelPx - overdragPx - deltaY)
        .coerceIn(-travelPx * .2f, travelPx)
    return MobsterDragPosition(
        (positionPx / travelPx).coerceIn(0f, 1f),
        (-positionPx).coerceAtLeast(0f)
    )
}

/** A fling while still expanding must collapse, not close the playback session. */
internal fun mobsterShouldDismiss(
    origin: Float, progress: Float, overdragPx: Float, distancePx: Float, velocityDp: Float
): Boolean = origin < .05f && progress == 0f && overdragPx > 0f &&
    (overdragPx >= distancePx || velocityDp > 1000f) && velocityDp >= -700f

/** The distance threshold must be reachable even for a short mini-player travel. */
internal fun mobsterDismissDistance(travelPx: Float, density: Float): Float =
    minOf(48f * density, travelPx * .2f).coerceAtLeast(0f)

internal fun mobsterExpandedAfterDrag(origin: Float, progress: Float, velocityDp: Float = 0f): Boolean =
    when {
        velocityDp < -700f -> true
        velocityDp > 700f -> false
        origin >= .5f -> progress > .72f
        else -> progress >= .28f
    }

@Composable
internal fun rememberMobsterPlayerMotion(key: Any?, initiallyExpanded: Boolean = false): MobsterPlayerMotion {
    val scope = rememberCoroutineScope()
    val motion = remember(key, scope) { MobsterPlayerMotion(initiallyExpanded, scope) }
    DisposableEffect(motion) {
        onDispose { motion.dispose() }
    }
    return motion
}

@Composable
internal fun Modifier.mobsterPlayerDrag(
    motion: MobsterPlayerMotion,
    travelPx: Float,
    onDismiss: (() -> Unit)? = null,
    onCollapsed: (() -> Unit)? = null,
    onSwipeUp: (() -> Unit)? = null
): Modifier {
    val travel by rememberUpdatedState(travelPx)
    val dismiss by rememberUpdatedState(onDismiss)
    val swipeUp by rememberUpdatedState(onSwipeUp)
    val collapsed by rememberUpdatedState(onCollapsed)
    return pointerInput(motion) {
        var displacement = 0f
        var gestureTravel = 1f
        val velocity = VelocityTracker()
        detectVerticalDragGestures(
            onDragStart = {
                displacement = 0f
                // Insets or orientation can change during settling. Do not
                // reinterpret previously accumulated finger movement.
                gestureTravel = travel.takeIf { it.isFinite() && it > 0f } ?: 1f
                velocity.resetTracking()
                motion.begin()
            },
            onVerticalDrag = { change, delta ->
                displacement += delta
                velocity.addPosition(change.uptimeMillis, androidx.compose.ui.geometry.Offset(0f, displacement))
                change.consume()
                motion.drag(delta, gestureTravel)
            },
            onDragEnd = {
                if (motion.dragStartedExpanded && displacement < -56f * density && swipeUp != null) {
                    motion.settle(true)
                    swipeUp?.invoke()
                } else motion.end(mobsterDismissDistance(gestureTravel, density), dismiss, collapsed, velocity.calculateVelocity().y / density)
            },
            onDragCancel = { motion.cancel() }
        )
    }
}

/** The container follows the source shape without permitting extreme sizes to hide the watch details. */
internal fun mobsterWatchAspect(width: Int, height: Int, pixelRatio: Float): Float {
    if (width <= 0 || height <= 0 || !pixelRatio.isFinite() || pixelRatio <= 0f) return 16f / 9f
    val ratio = width.toFloat() / height * pixelRatio
    return if (ratio.isFinite() && ratio > 0f) ratio.coerceIn(9f / 16f, 21f / 9f) else 16f / 9f
}

internal data class MobsterWatchGeometry(
    val compactWidth: Float,
    val compactHeight: Float,
    val expandedVideoHeight: Float,
    val compactBottomMargin: Float,
    val compactEndMargin: Float
)

/** All dimensions use the same units. Keep compact bounds inside even short split-screen windows. */
internal fun mobsterWatchGeometry(width: Float, height: Float, aspect: Float, header: Float): MobsterWatchGeometry {
    val w = width.coerceAtLeast(0f)
    val h = height.coerceAtLeast(0f)
    val ratio = aspect.takeIf { it.isFinite() && it > 0f }?.coerceIn(9f / 16f, 21f / 9f) ?: (16f / 9f)
    val end = minOf(12f, w * .04f)
    val expanded = mobsterExpandedWatchHeight(w, h, ratio, header)
    val compactHeightLimit = minOf(48f, h * .32f, expanded)
    val compactWidth = minOf(w * .30f, 110f, (w - 2f * end).coerceAtLeast(0f), compactHeightLimit * ratio)
    val compactHeight = compactWidth / ratio
    val bottom = minOf(88f, (h - compactHeight).coerceAtLeast(0f))
    return MobsterWatchGeometry(compactWidth, compactHeight, expanded, bottom, end)
}

/** A separate full-width shell leaves the compact live video tile source-shaped.
 * The same player is measured inside it throughout the compact/expanded transition. */
internal data class MobsterWatchStripGeometry(val width: Float, val height: Float, val side: Float, val bottom: Float)

internal fun mobsterWatchStripGeometry(width: Float, height: Float, geometry: MobsterWatchGeometry,
                                      navigationInset: Float): MobsterWatchStripGeometry {
    val w = width.coerceAtLeast(0f)
    val h = height.coerceAtLeast(0f)
    val side = minOf(12f, w * .04f)
    val stripHeight = minOf(64f, h, maxOf(geometry.compactHeight, 60f))
    val bottom = minOf(76f + navigationInset.coerceAtLeast(0f), (h - stripHeight).coerceAtLeast(0f))
    return MobsterWatchStripGeometry((w - 2f * side).coerceAtLeast(0f), stripHeight, side, bottom)
}
