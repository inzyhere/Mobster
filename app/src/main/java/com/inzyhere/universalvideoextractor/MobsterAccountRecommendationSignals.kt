package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Read existing account library data; never upload private local activity. */
internal object MobsterAccountRecommendationSignals {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val kinds = listOf("history" to "watch_start", "liked" to "like",
        "disliked" to "dislike", "saved" to "save")
    private var started = false

    @Synchronized
    fun start() {
        if (started) return
        started = true
        scope.launch {
            MobsterSession.accountId.collectLatest { owner ->
                if (owner == null) return@collectLatest
                while (MobsterSession.accountId.value == owner) {
                    try {
                        val epoch = MobsterNativeEngagement.versions(owner)?.second
                        if (epoch != null) {
                            val revision = MobsterNativeLibrary.changes.value
                            // Honor an existing explicit cloud revocation. A never
                            // configured account can use its existing library by default.
                            val state = MobsterEngagementSync.read(owner)
                            if (!state.enabled && state.revision > 0) {
                                MobsterNativeEngagement.updateAccountSignals(owner, epoch, emptyList())
                            } else {
                                val rows = ArrayList<JSONObject>()
                                for ((kind, type) in kinds) {
                                    val page = MobsterNativeLibrary.page(owner, kind)
                                    for (entry in page.entries.take(50)) {
                                        rows.add(JSONObject().put("type", type).put("url", entry.url)
                                            .put("title", entry.title).put("creator", entry.uploader)
                                            .put("platform", entry.platform).put("surface", "home")
                                            .put("at", entry.watchedAt))
                                    }
                                }
                                if (MobsterNativeLibrary.changes.value == revision)
                                    MobsterNativeEngagement.updateAccountSignals(owner, epoch,
                                        rows.sortedBy { it.optLong("at") })
                            }
                        }
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (_: Exception) { /* Offline: keep local recommendations. */ }
                    delay(15 * 60 * 1000L)
                }
            }
        }
    }
}
