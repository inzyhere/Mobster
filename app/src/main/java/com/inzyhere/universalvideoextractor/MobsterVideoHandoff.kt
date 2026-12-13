package com.inzyhere.universalvideoextractor

import android.app.Activity
import android.content.Intent
import android.os.SystemClock
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp

/** In-process, short-lived handoff. Never put a provider playback grant in an exported intent. */
internal object MobsterVideoHandoff {
    data class Official(val item: PlayerQueueItem, val positionMs: Long, val playing: Boolean,
                        val owner: MobsterFeedOwner, val issued: Long = SystemClock.elapsedRealtime())
    private var pendingOfficial: Official? = null

    fun offerOfficial(item: PlayerQueueItem, positionMs: Long, playing: Boolean) {
        if (youtubeVideoId(item.url) == null) return
        pendingOfficial = Official(item, positionMs.coerceAtLeast(0), playing, MobsterFeedOwner.capture())
    }

    fun takeOfficial(): Official? {
        val result = pendingOfficial
        pendingOfficial = null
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
internal fun Modifier.mobsterMinimizeDrag(onMinimize: () -> Unit): Modifier =
    pointerInput(onMinimize) {
        var dy = 0f
        detectVerticalDragGestures(
            onDragStart = { dy = 0f },
            onVerticalDrag = { change, amount -> change.consume(); dy += amount },
            onDragEnd = { if (dy >= 36.dp.toPx()) onMinimize() },
            onDragCancel = { dy = 0f }
        )
    }
