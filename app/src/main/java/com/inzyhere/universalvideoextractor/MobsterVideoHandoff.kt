package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.Intent
import android.os.SystemClock
import kotlinx.coroutines.flow.asStateFlow
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp

/** In-process, short-lived handoff. Never put a provider playback grant in an exported intent. */
internal object MobsterVideoHandoff {
    data class Official(val item: PlayerQueueItem, val positionMs: Long, val playing: Boolean,
                        val owner: MobsterFeedOwner, val issued: Long = SystemClock.elapsedRealtime(),
                        val expanded: Boolean = false)
    data class Native(val item: PlayerQueueItem, val surface: String,
                      val queue: List<PlayerQueueItem>, val owner: MobsterFeedOwner)
    // Metadata only; the service remains the authority on the live media and playhead.
    private var native: Native? = null
    fun rememberNative(item: PlayerQueueItem, surface: String, queue: List<PlayerQueueItem>) {
        native = Native(item, surface, queue.take(20), MobsterFeedOwner.capture())
    }
    fun nativeFor(url: String): Native? {
        val current = native ?: return null
        if (!current.owner.matchesCurrent() || current.item.url != url) {
            native = null
            return null
        }
        return current
    }
    fun clearNative() { native = null }

    private val pending = kotlinx.coroutines.flow.MutableStateFlow<Official?>(null)
    val official = pending.asStateFlow()

    fun offerOfficial(item: PlayerQueueItem, positionMs: Long, playing: Boolean,
                      expanded: Boolean = false) {
        if (youtubeVideoId(item.url) == null) return
        pending.value = Official(item, positionMs.coerceAtLeast(0), playing,
            MobsterFeedOwner.capture(), expanded = expanded)
    }

    fun takeOfficial(): Official? {
        val result = pending.value
        pending.value = null
        return result?.takeIf { it.owner.matchesCurrent() && SystemClock.elapsedRealtime() - it.issued in 0L..15_000L }
    }

    fun minimize(activity: Activity) {
        // Return to the existing feed task, including when opened from search/downloads.
        activity.startActivity(Intent(activity, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        activity.finish()
        @Suppress("DEPRECATION")
        activity.overridePendingTransition(android.R.anim.fade_in, android.R.anim.fade_out)
    }
}

/** A dedicated drag handle avoids intercepting seek bars and provider controls. */
@androidx.compose.runtime.Composable
internal fun Modifier.mobsterMinimizeDrag(
    onProgress: (Float) -> Unit = {},
    onMinimize: () -> Unit
): Modifier {
    val currentMinimize = androidx.compose.runtime.rememberUpdatedState(onMinimize)
    val currentProgress = androidx.compose.runtime.rememberUpdatedState(onProgress)
    return pointerInput(Unit) {
        var dy = 0f
        detectVerticalDragGestures(
            onDragStart = { dy = 0f; currentProgress.value(0f) },
            onVerticalDrag = { change, amount ->
                change.consume()
                dy += amount
                currentProgress.value((dy / 120.dp.toPx()).coerceIn(0f, 1f))
            },
            onDragEnd = {
                if (dy >= 48.dp.toPx()) currentMinimize.value()
                else currentProgress.value(0f)
            },
            onDragCancel = { dy = 0f; currentProgress.value(0f) }
        )
    }
}
