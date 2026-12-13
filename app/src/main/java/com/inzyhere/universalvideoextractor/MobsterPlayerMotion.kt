package com.inzyhere.universalvideoextractor

import androidx.compose.animation.core.animate
import androidx.compose.animation.core.spring
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/**
 * A single normalized progress coordinate for audio, native video and official
 * video. Finger deltas are applied directly; only settling uses an animation.
 * 0 = compact, 1 = expanded. No playback commands belong in this state.
 */
internal class MobsterPlayerMotion(initiallyExpanded: Boolean, private val scope: CoroutineScope) {
    var progress by mutableFloatStateOf(if (initiallyExpanded) 1f else 0f)
        private set
    private var origin = progress
    private var animation: Job? = null
    private var downwardOverdrag = 0f

    fun begin() {
        animation?.cancel()
        origin = progress
        downwardOverdrag = 0f
    }
    fun drag(deltaY: Float, travelPx: Float) {
        if (travelPx <= 0f) return
        val next = progress - deltaY / travelPx
        downwardOverdrag = if (next < 0f) (downwardOverdrag + deltaY).coerceAtLeast(0f) else 0f
        progress = next.coerceIn(0f, 1f)
    }
    fun settle(expanded: Boolean, after: () -> Unit = {}) {
        animation?.cancel()
        animation = scope.launch {
            val target = if (expanded) 1f else 0f
            animate(progress, target, animationSpec = spring(dampingRatio = 0.9f, stiffness = 420f)) { value, _ ->
                progress = value.coerceIn(0f, 1f)
            }
            progress = target
            after()
        }
    }
    fun end(dismissDistancePx: Float, onDismiss: (() -> Unit)? = null, onCollapsed: (() -> Unit)? = null) {
        if (origin < .05f && downwardOverdrag >= dismissDistancePx && onDismiss != null) {
            settle(false, onDismiss)
            return
        }
        val expanded = if (origin >= .5f) progress > .72f else progress >= .28f
        settle(expanded, if (!expanded && origin >= .5f) onCollapsed ?: {} else {})
    }
    fun cancel() = settle(origin >= .5f)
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
    onCollapsed: (() -> Unit)? = null
): Modifier {
    val travel by rememberUpdatedState(travelPx)
    val dismiss by rememberUpdatedState(onDismiss)
    val collapsed by rememberUpdatedState(onCollapsed)
    return pointerInput(motion) {
        detectVerticalDragGestures(
            onDragStart = { motion.begin() },
            onVerticalDrag = { change, delta -> change.consume(); motion.drag(delta, travel) },
            onDragEnd = { motion.end(48f * density, dismiss, collapsed) },
            onDragCancel = { motion.cancel() }
        )
    }
}
