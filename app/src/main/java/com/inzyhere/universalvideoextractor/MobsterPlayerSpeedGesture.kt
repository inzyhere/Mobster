package com.inzyhere.universalvideoextractor

import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.geometry.Offset
import kotlin.math.abs

internal enum class MobsterBoostState { Normal, Temporary, Locked }

/** Boost belongs to one media owner. Restore only our rate, not a newer manual choice. */
internal class MobsterSpeedLatch(private val read: () -> Float, private val write: (Float) -> Unit) {
    var state = MobsterBoostState.Normal
        private set
    private var original = 1f
    fun begin() {
        if (state != MobsterBoostState.Normal) return
        original = read()
        write(2f)
        state = MobsterBoostState.Temporary
    }
    fun lockOrRelease() {
        when (state) {
            MobsterBoostState.Temporary -> state = MobsterBoostState.Locked
            MobsterBoostState.Locked -> reset()
            MobsterBoostState.Normal -> Unit
        }
    }
    fun end() {
        if (state == MobsterBoostState.Temporary) reset()
    }
    fun reset() {
        if (state != MobsterBoostState.Normal && read() == 2f) write(original)
        state = MobsterBoostState.Normal
    }
}

internal fun mobsterSpeedLockDrag(dx: Float, dy: Float, threshold: Float): Boolean =
    dx.isFinite() && dy.isFinite() && threshold > 0f && dy >= threshold && dy > abs(dx) * 1.25f

/** Recognize a two-finger press or an edge hold, then consume its downward lock gesture
 * before the vertical pager/watch drag. Ordinary swipes and taps remain available. */
@Composable
internal fun Modifier.mobsterPlayerSpeedGesture(
    identity: Any,
    canBoost: () -> Boolean,
    onBegin: () -> Unit,
    onLockOrRelease: () -> Unit,
    onEnd: () -> Unit
): Modifier {
    val allowed by rememberUpdatedState(canBoost)
    val begin by rememberUpdatedState(onBegin)
    val lock by rememberUpdatedState(onLockOrRelease)
    val end by rememberUpdatedState(onEnd)
    return pointerInput(identity) {
        awaitEachGesture {
            val first = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
            val edge = minOf(48.dp.toPx(), size.width * .2f)
            val edgePress = first.position.x <= edge || first.position.x >= size.width - edge
            var holdEligible = edgePress
            var boosted = false
            var switched = false
            var motion = Offset.Zero
            try {
                while (true) {
                    val event = if (holdEligible && !boosted) {
                        val remaining = viewConfiguration.longPressTimeoutMillis -
                            (currentEvent.changes.firstOrNull { it.id == first.id }?.uptimeMillis
                                ?.minus(first.uptimeMillis) ?: 0L)
                        if (remaining > 0) withTimeoutOrNull(remaining) {
                            awaitPointerEvent(PointerEventPass.Initial)
                        } else null
                    } else awaitPointerEvent(PointerEventPass.Initial)
                    if (!allowed()) break
                    if (event == null) {
                        holdEligible = false
                        boosted = true
                        begin()
                        continue
                    }
                    val pressed = event.changes.filter { it.pressed }
                    if (pressed.isEmpty()) break
                    if (!boosted && event.changes.any { it.isConsumed }) break
                    if (!boosted && pressed.size >= 2) {
                        boosted = true
                        holdEligible = false
                        begin()
                    }
                    if (boosted) {
                        val stable = pressed.filter { it.previousPressed }
                        if (stable.isNotEmpty()) {
                            val delta = stable.fold(Offset.Zero) { sum, change ->
                                sum + (change.position - change.previousPosition)
                            } / stable.size.toFloat()
                            motion += delta
                        }
                        event.changes.forEach { it.consume() }
                        if (!switched && mobsterSpeedLockDrag(motion.x, motion.y, 64.dp.toPx())) {
                            switched = true
                            lock()
                        }
                    } else {
                        // Once an ordinary drag starts, let the pager/watch navigate it.
                        val change = pressed.firstOrNull { it.id == first.id } ?: break
                        if ((change.position - first.position).getDistance() >= viewConfiguration.touchSlop) break
                    }
                }
            } finally {
                if (boosted) end()
            }
        }
    }
}
