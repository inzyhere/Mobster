package com.inzyhere.universalvideoextractor

import org.json.JSONObject

/**
 * Bounded, in-memory personalization for the active native account.
 * No automatic cloud-learning upload, disk write or background polling.
 * All callers must supply the captured Mobster UUID.
 */
internal object MobsterNativeEngagement {
    private const val MAX_EVENTS = 1000
    private var owner: String? = null
    private val events = ArrayList<JSONObject>()
    private val acceptedTypes = setOf(
        "impression", "watch_start", "watch_duration", "watch_complete", "replay", "search",
        "like", "unlike", "dislike", "undislike", "save", "unsave", "not_interested",
        "undo_not_interested", "swipe_away", "satisfied", "not_satisfied",
        "undo_satisfaction", "share_intent"
    )

    @Synchronized
    fun bind(id: String?) {
        if (owner == id) return
        owner = id
        events.clear()
    }

    private fun valid(id: String): Boolean =
        owner == id && MobsterSession.accountId.value == id

    @Synchronized
    fun rows(id: String): List<JSONObject> =
        if (valid(id)) events.map { JSONObject(it.toString()) } else emptyList()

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
        if (type == "watch_duration") events.removeAll {
            it.optString("type") == type && it.optString("url") == url && it.optString("surface") == surface
        }
        val row = JSONObject().put("type", type).put("url", url).put("surface", surface).put("at", at)
        for ((field, limit) in listOf("title" to 300, "creator" to 200, "platform" to 80,
                "topic" to 300, "query" to 300, "thumbnail" to 2048)) {
            row.put(field, event.optString(field).take(limit))
        }
        row.put("duration", event.optLong("duration").coerceAtLeast(0L))
            .put("value", event.optLong("value").coerceAtLeast(0L))
            .put("position", event.optInt("position", -1).coerceAtLeast(-1))
        events.add(row)
        if (events.size > MAX_EVENTS) events.subList(0, events.size - MAX_EVENTS).clear()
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
    }

    @Synchronized
    fun clearWatch(id: String, url: String? = null) {
        if (!valid(id)) return
        events.removeAll { it.optString("type") in setOf("watch_start", "watch_duration", "watch_complete", "replay") &&
            (url == null || it.optString("url") == url) }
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
