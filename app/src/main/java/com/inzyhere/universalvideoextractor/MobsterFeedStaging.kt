package com.inzyhere.universalvideoextractor

import android.content.Context
import android.os.SystemClock
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.unit.dp
import com.chaquo.python.Python
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Newly discovered candidates, not a publication-time or push-notification claim. */
internal object MobsterFeedStaging {
    const val INTERVAL_MS = 120_000L
    const val MAX_ITEMS = 12
    fun <T> unseen(incoming: List<T>, existing: List<T>, identity: (T) -> String): List<T> {
        val seen = existing.mapTo(HashSet(), identity)
        return incoming.filter { seen.add(identity(it)) }.take(MAX_ITEMS)
    }

    fun fresh(now: Long, issued: Long, live: Boolean): Boolean =
        now >= issued && now - issued <= if (live) 60_000L else 120_000L

    suspend fun discovery(context: Context, query: String, surface: String, existing: List<String>): JSONObject =
        withContext(Dispatchers.IO) {
            require(surface in setOf("home", "live", "shorts"))
            ensureVidzapPython(context)
            val profile = FeedEngagement.profile(context)
            FeedEngagement.addSeenCandidates(profile, existing)
            JSONObject(Python.getInstance().getModule("feed_bridge")
                .callAttr("search_videos", query, 12, 0, profile.toString(), surface).toString())
        }
}

internal data class MobsterStagedBatch<T>(val rows: List<T>, val issued: Long = SystemClock.elapsedRealtime())

/** Foreground-only polling; a busy feed skips a tick rather than queues another request. */
@Composable
internal fun MobsterStagingPoll(generation: Any?, resumed: Boolean, eligible: () -> Boolean,
                                probe: suspend () -> Unit) {
    val latestEligible by rememberUpdatedState(eligible)
    val latestProbe by rememberUpdatedState(probe)
    LaunchedEffect(generation, resumed) {
        if (!resumed) return@LaunchedEffect
        while (true) {
            delay(MobsterFeedStaging.INTERVAL_MS)
            if (latestEligible()) {
                try { latestProbe() }
                catch (e: CancellationException) { throw e }
                catch (_: Exception) { /* optional discovery never replaces the visible error state */ }
            }
        }
    }
}

@Composable
internal fun MobsterNewContentBanner(count: Int, enabled: Boolean, onShow: () -> Unit,
                                     onDismiss: () -> Unit, modifier: Modifier = Modifier,
                                     noun: String = "recommendations") {
    if (count <= 0) return
    Surface(modifier, shape = androidx.compose.foundation.shape.RoundedCornerShape(24.dp),
        color = MaterialTheme.colorScheme.primaryContainer, tonalElevation = 4.dp,
        shadowElevation = 2.dp) {
        Row(Modifier.padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            TextButton(enabled = enabled, onClick = onShow) { Text("$count new $noun") }
            TextButton(onClick = onDismiss) { Text("Dismiss") }
        }
    }
}
