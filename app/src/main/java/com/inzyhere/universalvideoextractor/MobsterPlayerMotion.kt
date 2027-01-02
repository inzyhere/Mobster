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
    var downwardOverdrag by mutableFloatStateOf(0f)
        private set

    fun begin() {
        animation?.cancel()
        origin = progress
        dragging = true
        downwardOverdrag = 0f
    }
    fun drag(deltaY: Float, travelPx: Float) {
        if (travelPx <= 0f) return
        val next = progress - deltaY / travelPx
        downwardOverdrag = if (next < 0f)
            (downwardOverdrag - next * travelPx).coerceAtMost(travelPx * .2f)
        else if (next == 0f) downwardOverdrag else 0f
        progress = next.coerceIn(0f, 1f)
    }
    fun settle(expanded: Boolean, after: () -> Unit = {}) {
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
    fun end(dismissDistancePx: Float, onDismiss: (() -> Unit)? = null, onCollapsed: (() -> Unit)? = null, velocityDp: Float = 0f) {
        if (origin < .05f && (downwardOverdrag >= dismissDistancePx || velocityDp > 1000f) && onDismiss != null) {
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
}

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
    return remember(key, scope) { MobsterPlayerMotion(initiallyExpanded, scope) }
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
        val velocity = VelocityTracker()
        detectVerticalDragGestures(
            onDragStart = { displacement = 0f; velocity.resetTracking(); motion.begin() },
            onVerticalDrag = { change, delta ->
                displacement += delta
                velocity.addPosition(change.uptimeMillis, androidx.compose.ui.geometry.Offset(0f, displacement))
                change.consume()
                motion.drag(delta, travel)
            },
            onDragEnd = {
                if (motion.dragStartedExpanded && displacement < -56f * density && swipeUp != null) {
                    motion.settle(true)
                    swipeUp?.invoke()
                } else motion.end(48f * density, dismiss, collapsed, velocity.calculateVelocity().y / density)
            },
            onDragCancel = { motion.cancel() }
        )
    }
}
