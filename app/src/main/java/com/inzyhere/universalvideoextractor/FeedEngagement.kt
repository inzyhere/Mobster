package com.inzyhere.universalvideoextractor

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/** Bounded, on-device implicit/explicit feedback store. No account sync or telemetry upload. */
object FeedEngagement {
    private const val PREFS = "mobster_engagement"
    private const val EVENTS = "events"

    fun record(
        context: Context,
        type: String,
        url: String,
        title: String,
        creator: String = "",
        platform: String = "",
        topic: String = "",
        value: Long = 0L
    ) {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val rows = runCatching { JSONArray(prefs.getString(EVENTS, "[]")) }.getOrElse { JSONArray() }
        // Avoid duplicate impression spam from recomposition/visibility updates.
        if (type == "impression") {
            for (i in 0 until rows.length()) {
                val old = rows.optJSONObject(i) ?: continue
                if (old.optString("type") == type && old.optString("url") == url) return
            }
        }
        rows.put(JSONObject().put("type", type).put("url", url).put("title", title)
            .put("creator", creator).put("platform", platform).put("topic", topic)
            .put("value", value).put("at", System.currentTimeMillis()))
        val bounded = JSONArray()
        for (i in (rows.length() - 1000).coerceAtLeast(0) until rows.length()) {
            bounded.put(rows.getJSONObject(i))
        }
        prefs.edit().putString(EVENTS, bounded.toString()).apply()
    }

    fun wasWatched(context: Context, url: String): Boolean {
        val rows = runCatching {
            JSONArray(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(EVENTS, "[]"))
        }.getOrElse { JSONArray() }
        for (i in 0 until rows.length()) {
            val event = rows.optJSONObject(i) ?: continue
            if (event.optString("url") == url &&
                event.optString("type") in setOf("watch_start", "watch_duration", "watch_complete", "replay")) return true
        }
        return false
    }

    fun profile(context: Context): JSONObject {
        val rows = runCatching {
            JSONArray(context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(EVENTS, "[]"))
        }.getOrElse { JSONArray() }
        val watched = JSONArray()
        val searched = JSONArray()
        val liked = JSONArray()
        val disliked = JSONArray()
        val skipped = JSONArray()
        val saved = JSONArray()
        val creators = JSONObject()
        val topics = JSONObject()
        val seen = JSONArray()
        for (i in 0 until rows.length()) {
            val e = rows.optJSONObject(i) ?: continue
            val title = e.optString("title")
            val creator = e.optString("creator")
            val topic = e.optString("topic")
            val url = e.optString("url")
            when (e.optString("type")) {
                "watch_start", "watch_complete", "replay" -> if (title.isNotBlank()) watched.put(title)
                "watch_duration" -> if (e.optLong("value") >= 8L && title.isNotBlank()) watched.put(title)
                "search" -> if (title.isNotBlank()) searched.put(title)
                "like" -> if (title.isNotBlank()) liked.put(title)
                "dislike" -> if (title.isNotBlank()) disliked.put(title)
                "swipe_away", "not_interested" -> if (title.isNotBlank()) skipped.put(title)
                "save" -> if (title.isNotBlank()) saved.put(title)
            }
            if (e.optString("type") == "impression" && url.isNotBlank()) seen.put(url)
            val weight = when (e.optString("type")) {
                "watch_complete", "replay", "like", "save" -> 2
                "watch_start", "watch_duration" -> 1
                "dislike", "not_interested", "swipe_away" -> -2
                else -> 0
            }
            if (weight != 0 && creator.isNotBlank()) {
                creators.put(creator, creators.optInt(creator, 0) + weight)
            }
            if (weight != 0 && topic.isNotBlank()) {
                topics.put(topic, topics.optInt(topic, 0) + weight)
            }
        }
        return JSONObject().put("watched_titles", watched).put("searched_queries", searched)
            .put("liked_titles", liked).put("disliked_titles", disliked)
            .put("skipped_titles", skipped).put("saved_titles", saved)
            .put("seen_urls", seen).put("creator_affinity", creators).put("topic_affinity", topics)
    }
}
