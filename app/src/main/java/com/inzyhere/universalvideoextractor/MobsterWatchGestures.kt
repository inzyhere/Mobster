package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.util.VelocityTracker
import kotlin.math.abs

/** Applied only to the video hit area, never the seek bar or buttons.
 * A pinch cancels an in-progress drag; a vertical fullscreen exit cannot minimize. */
@Composable
internal fun Modifier.mobsterWatchSurfaceGestures(
    motion: MobsterPlayerMotion,
    fullscreen: Boolean,
    travelPx: Float,
    canControl: () -> Boolean,
    onEnterFullscreen: () -> Unit,
    onExitFullscreen: () -> Unit,
    onMinimize: () -> Unit,
    onZoom: (Float) -> Unit
): Modifier {
    val latestTravel by rememberUpdatedState(travelPx)
    val allowed by rememberUpdatedState(canControl)
    val enter by rememberUpdatedState(onEnterFullscreen)
    val exit by rememberUpdatedState(onExitFullscreen)
    val minimize by rememberUpdatedState(onMinimize)
    val zoom by rememberUpdatedState(onZoom)
    return pointerInput(motion, fullscreen) {
        awaitEachGesture {
            val first = awaitFirstDown(requireUnconsumed = false)
            val tracker = VelocityTracker()
            var displacement = Offset.Zero
            var pinching = false
            var dragging = false
            var ended = false
            val travel = latestTravel.takeIf { it.isFinite() && it > 0f } ?: 1f
            tracker.addPosition(first.uptimeMillis, Offset.Zero)
            try {
                do {
                    val event = awaitPointerEvent()
                    if (!allowed()) break
                    val pointers = event.changes.count { it.pressed }
                    if (event.changes.any { it.isConsumed }) {
                        if (dragging && !fullscreen) motion.cancel()
                        dragging = false
                        break
                    }
                    if (pointers >= 2) {
                        if (dragging && !fullscreen) motion.cancel()
                        dragging = false
                        pinching = true
                        if (fullscreen) {
                            val scale = event.calculateZoom()
                            if (scale.isFinite() && scale > 0f) zoom(scale)
                        }
                        event.changes.forEach { it.consume() }
                    } else if (!pinching) {
                        val change = event.changes.firstOrNull { it.id == first.id } ?: break
                        if (change.pressed) {
                            if (change.isConsumed && !dragging) break
                            val delta = change.position - change.previousPosition
                            displacement += delta
                            tracker.addPosition(change.uptimeMillis, displacement)
                            if (!dragging && abs(displacement.y) > viewConfiguration.touchSlop &&
                                abs(displacement.y) > abs(displacement.x) * 1.25f) {
                                dragging = true
                                if (!fullscreen) { motion.begin(); motion.drag(displacement.y, travel) }
                            } else if (dragging && !fullscreen) motion.drag(delta.y, travel)
                            if (dragging) change.consume()
                        }
                    }
                } while (event.changes.any { it.pressed })
                if (dragging && !pinching && allowed()) {
                    when (mobsterWatchGesture(fullscreen, displacement.y / density, tracker.calculateVelocity().y / density)) {
                        MobsterWatchGesture.ENTER_FULLSCREEN -> enter()
                        MobsterWatchGesture.EXIT_FULLSCREEN -> exit()
                        MobsterWatchGesture.MINIMIZE -> minimize()
                        MobsterWatchGesture.KEEP_WATCH -> if (!fullscreen) motion.settle(true)
                    }
                    ended = true
                }
            } finally {
                if (dragging && !fullscreen && !ended) motion.cancel()
            }
        }
    }
}
