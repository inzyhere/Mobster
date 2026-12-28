package com.inzyhere.universalvideoextractor

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Bounded personalization for the active native account.
 * Default encrypted local persistence and read-only account library ranking signals.
 * All callers must supply the captured Mobster UUID.
 */
internal object MobsterNativeEngagement {
    private const val MAX_EVENTS = 1000
    private var owner: String? = null
    private val events = ArrayList<JSONObject>()
    private val accountSignals = ArrayList<JSONObject>()
    private var mutation = 0L
    private var privacyEpoch = 0L

    @Synchronized
    fun versions(id: String): Pair<Long, Long>? =
        if (valid(id)) mutation to privacyEpoch else null

    @Synchronized
    fun restoreCloud(id: String, expectedMutation: Long, rows: List<JSONObject>): Boolean {
        if (!valid(id) || mutation != expectedMutation) return false
        events.clear()
        events.addAll(rows.takeLast(MAX_EVENTS).map { JSONObject(it.toString()) })
        mutation++
        privacyEpoch++
        MobsterRankingChanges.invalidate()
        scheduleFlush()
        return true
    }
    private var storage: MobsterEngagementStorage? = null
    private val persisted = MutableStateFlow(false)
    val persistenceEnabled = persisted.asStateFlow()
    private val failed = MutableStateFlow(false)
    val persistenceFailed = failed.asStateFlow()
    private val flushes = Channel<Unit>(Channel.CONFLATED)

    init {
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            for (request in flushes) {
                delay(3000)
                while (flushes.tryReceive().isSuccess) { /* coalesce pending changes */ }
                flush()
            }
        }
    }

    @Synchronized
    fun initialize(context: Context) {
        if (storage == null) storage = MobsterEngagementStorage(context.applicationContext)
    }

    @Synchronized
    private fun flush() {
        val id = owner ?: return
        if (!persisted.value || !valid(id)) return
        try {
            storage?.save(id, events) ?: error("Storage unavailable")
            failed.value = false
        } catch (_: Exception) {
            failed.value = true
        }
    }

    private fun scheduleFlush() {
        if (persisted.value) flushes.trySend(Unit)
    }

    /** Call from Dispatchers.IO. Never retains another account's file. */
    @Synchronized
    fun setPersistence(id: String, enabled: Boolean): Boolean {
        if (!valid(id)) return false
        val store = storage ?: return false
        return try {
            if (enabled) store.save(id, events) else store.erase()
            persisted.value = enabled
            if (!enabled) MobsterSearchDiskCache.invalidateAll()
            failed.value = false
            true
        } catch (_: Exception) {
            failed.value = true
            false
        }
    }

    @Synchronized
    fun clearLocalSignals(id: String): Boolean {
        if (!valid(id)) return false
        events.clear()
        accountSignals.clear()
        MobsterSearchDiskCache.invalidateAll()
        mutation++
        privacyEpoch++
        MobsterRankingChanges.invalidate()
        if (!persisted.value) return true
        flush()
        return !failed.value
    }
    private val acceptedTypes = setOf(
        "impression", "watch_start", "watch_duration", "watch_complete", "replay", "search",
        "like", "unlike", "dislike", "undislike", "save", "unsave", "not_interested",
        "undo_not_interested", "swipe_away", "satisfied", "not_satisfied",
        "undo_satisfaction", "share_intent", "image_view_duration", "text_view_duration"
    )

    @Synchronized
    fun bind(id: String?) {
        if (owner == id && id != null) return
        val previous = owner
        owner = id
        events.clear()
        accountSignals.clear()
        mutation++
        privacyEpoch++
        MobsterRankingChanges.invalidate()
        persisted.value = false
        failed.value = false
        try {
            val store = storage ?: return
            if (id == null || (previous != null && previous != id)) {
                store.erase()
            } else {
                store.load(id)?.let { events.addAll(it.takeLast(MAX_EVENTS)) }
            }
            // No account file for guests. A signed-in account automatically
            // receives its own encrypted cache; an old owner is erased first.
            if (id != null) {
                persisted.value = true
                scheduleFlush()
            }
        } catch (_: Exception) {
            failed.value = true
            // A damaged cache is never used for personalization.
            runCatching { storage?.erase() }
        }
    }

    private fun valid(id: String): Boolean =
        owner == id && MobsterSession.accountId.value == id

    @Synchronized
    fun rows(id: String): List<JSONObject> {
        if (!valid(id)) return emptyList()
        val localKeys = events.map { it.optString("type") to it.optString("url") }.toSet()
        return (accountSignals.filterNot { (it.optString("type") to it.optString("url")) in localKeys } + events)
            .sortedBy { it.optLong("at") }.takeLast(MAX_EVENTS).map { JSONObject(it.toString()) }
    }

    /** Cloud snapshots contain local observations only, never derived server library rows. */
    @Synchronized
    fun snapshotRows(id: String): List<JSONObject> =
        if (valid(id)) events.map { JSONObject(it.toString()) } else emptyList()

    @Synchronized
    fun updateAccountSignals(id: String, expectedPrivacyEpoch: Long, rows: List<JSONObject>): Boolean {
        if (!valid(id) || privacyEpoch != expectedPrivacyEpoch) return false
        val next=rows.takeLast(200)
        if(accountSignals.map { it.toString() }!=next.map { it.toString() }) {
            accountSignals.clear()
            accountSignals.addAll(next.map { JSONObject(it.toString()) })
            MobsterRankingChanges.invalidate()
        }
        return true
    }

    @Synchronized
    fun record(id: String, event: JSONObject) {
        if (!valid(id)) return
        val type = event.optString("type")
        if (type !in acceptedTypes) return
        val url = event.optString("url")
        if (url.length > 2048) return
        val surface = event.optString("surface", "home").take(32)
        val at = maxOf(System.currentTimeMillis(), (events.lastOrNull()?.optLong("at") ?: 0L) + 1L)
        if (type == "impression" && events.asReversed().any {
                it.optString("type") == type && it.optString("url") == url &&
                    it.optString("surface") == surface && at - it.optLong("at") < 30_000L
            }) return
        if (type in setOf("image_view_duration", "text_view_duration")) {
            val expected = if(type=="image_view_duration") "image" else "text"
            if(event.optString("media_type")!=expected || event.optLong("value") !in 1L..20L) return
        }
        if (type == "watch_duration") events.removeAll {
            it.optString("type") == type && it.optString("url") == url && it.optString("surface") == surface
        }
        val row = JSONObject().put("type", type).put("url", url).put("surface", surface).put("at", at)
        for ((field, limit) in listOf("title" to 300, "creator" to 200, "platform" to 80,
                "topic" to 300, "query" to 300, "thumbnail" to 2048)) {
            row.put(field, event.optString(field).take(limit))
        }
        event.optString("media_type").takeIf { it in setOf("image","text","audio","video","live") }
            ?.let { row.put("media_type",it) }
        row.put("duration", event.optLong("duration").coerceAtLeast(0L))
            .put("value", event.optLong("value").coerceAtLeast(0L))
            .put("position", event.optInt("position", -1).coerceAtLeast(-1))
        events.add(row)
        mutation++
        MobsterRankingChanges.feedback(row)
        if (events.size > MAX_EVENTS) events.subList(0, events.size - MAX_EVENTS).clear()
        scheduleFlush()
    }

    @Synchronized
    fun satisfaction(id: String, url: String, surface: String): String {
        if (!valid(id)) return ""
        return when (events.lastOrNull {
            it.optString("url") == url && it.optString("surface") == surface &&
                it.optString("type") in setOf("satisfied", "not_satisfied", "undo_satisfaction")
        }?.optString("type")) {
            "satisfied" -> "positive"
            "not_satisfied" -> "negative"
            else -> ""
        }
    }

    @Synchronized
    fun setSatisfaction(id: String, event: JSONObject, positive: Boolean): String {
        if (!valid(id)) return ""
        val url = event.optString("url")
        val surface = event.optString("surface")
        if (url.isBlank() || url.length > 2048 || surface !in setOf("home", "shorts")) return ""
        val selected = if (positive) "positive" else "negative"
        val next = if (satisfaction(id, url, surface) == selected) "" else selected
        event.put("type", when (next) {
            "positive" -> "satisfied"
            "negative" -> "not_satisfied"
            else -> "undo_satisfaction"
        })
        record(id, event)
        return next
    }

    @Synchronized
    fun clearSearch(id: String, term: String? = null) {
        if (!valid(id)) return
        events.removeAll { it.optString("type") == "search" &&
            (term == null || it.optString("title") == term) }
        mutation++
        privacyEpoch++
        MobsterRankingChanges.invalidate()
        scheduleFlush()
    }

    @Synchronized
    fun clearWatch(id: String, url: String? = null) {
        if (!valid(id)) return
        events.removeAll { it.optString("type") in setOf("watch_start", "watch_duration", "watch_complete", "replay") &&
            (url == null || it.optString("url") == url) }
        accountSignals.removeAll { it.optString("type") == "watch_start" &&
            (url == null || it.optString("url") == url) }
        mutation++
        privacyEpoch++
        MobsterRankingChanges.invalidate()
        scheduleFlush()
    }

    @Synchronized
    fun confirmedLibraryChange(id: String, kind: String, body: JSONObject, metadata: JSONObject = body) {
        if (!valid(id)) return
        val action = body.optString("action")
        val url = body.optString("url")
        if (kind == "history") {
            if (action == "clear") clearWatch(id)
            else if (action == "remove") clearWatch(id, url)
            return
        }
        val type = when (kind) {
            "liked" -> if (action == "put") "like" else "unlike"
            "disliked" -> if (action == "put") "dislike" else "undislike"
            "saved" -> if (action == "put") "save" else "unsave"
            else -> return
        }
        val previous = events.lastOrNull { it.optString("url") == url && it.optString("title").isNotBlank() }
        val row = JSONObject().put("type", type).put("url", url)
            .put("title", metadata.optString("title").ifBlank { previous?.optString("title").orEmpty() })
            .put("creator", metadata.optString("uploader").ifBlank { previous?.optString("creator").orEmpty() })
            .put("platform", metadata.optString("platform").ifBlank { previous?.optString("platform").orEmpty() })
            .put("thumbnail", metadata.optString("thumbnail").ifBlank { previous?.optString("thumbnail").orEmpty() })
        record(id, row)
    }

    @Synchronized
    fun selectedTitles(id: String, kind: String): List<String> {
        if (!valid(id)) return emptyList()
        val selected = linkedMapOf<String, String>()
        for (row in events) {
            val url = row.optString("url")
            val type = row.optString("type")
            when (kind) {
                "liked" -> when (type) {
                    "like" -> selected[url] = row.optString("title")
                    "unlike", "dislike" -> selected.remove(url)
                    else -> Unit
                }
                "disliked" -> when (type) {
                    "dislike" -> selected[url] = row.optString("title")
                    "undislike", "like" -> selected.remove(url)
                    else -> Unit
                }
                "saved" -> when (type) {
                    "save" -> selected[url] = row.optString("title")
                    "unsave" -> selected.remove(url)
                    else -> Unit
                }
            }
        }
        return selected.values.filter(String::isNotBlank)
    }
}
