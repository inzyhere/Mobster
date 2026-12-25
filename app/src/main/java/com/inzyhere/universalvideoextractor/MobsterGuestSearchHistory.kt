package com.inzyhere.universalvideoextractor

import android.content.Context
import java.text.Normalizer
import java.util.Locale
import org.json.JSONArray
import org.json.JSONObject

/** Device-only history. It has no account ID and is never transferred to a signed-in account. */
internal object MobsterGuestSearchHistory {
    private const val LIMIT = 30
    private const val TTL_MS = 90L * 24 * 60 * 60 * 1000
    private const val KEY = "queries"
    data class Entry(val query: String, val topic: String, val at: Long)

    fun normalize(raw: String): String? {
        if (raw.any { it.isISOControl() }) return null
        return Normalizer.normalize(raw.trim().replace(Regex("\\s+"), " "), Normalizer.Form.NFKC)
            .takeIf { it.length in 1..512 }
    }

    private fun key(query: String) = query.lowercase(Locale.ROOT)
    private fun prefs(context: Context) = context.applicationContext
        .getSharedPreferences("mobster_guest_search_history_v1", Context.MODE_PRIVATE)

    internal fun update(entries: List<Entry>, query: String, topic: String, now: Long): List<Entry> {
        val clean = normalize(query) ?: return entries
        val previous = entries.filter { now - it.at in 0..TTL_MS && key(it.query) != key(clean) }
        return (listOf(Entry(clean, topic.take(40), now)) + previous).take(LIMIT)
    }

    @Synchronized fun entries(context: Context): List<Entry> = runCatching {
        val rows = JSONArray(prefs(context).getString(KEY, "[]") ?: "[]")
        val now = System.currentTimeMillis()
        (0 until minOf(rows.length(), LIMIT)).mapNotNull { i ->
            val row = rows.optJSONObject(i) ?: return@mapNotNull null
            val query = normalize(row.optString("query")) ?: return@mapNotNull null
            val at = row.optLong("at")
            if (now - at !in 0..TTL_MS) null else Entry(query, row.optString("topic").take(40), at)
        }.distinctBy { key(it.query) }.sortedByDescending { it.at }
    }.getOrDefault(emptyList())

    private fun persist(context: Context, entries: List<Entry>) {
        val rows = JSONArray().apply { entries.forEach {
            put(JSONObject().put("query", it.query).put("topic", it.topic).put("at", it.at))
        } }
        prefs(context).edit().putString(KEY, rows.toString()).apply()
    }

    @Synchronized fun record(context: Context, query: String, topic: String, at: Long) =
        persist(context, update(entries(context), query, topic, at))

    @Synchronized fun remove(context: Context, query: String) {
        val clean = normalize(query) ?: return
        persist(context, entries(context).filterNot { key(it.query) == key(clean) })
    }

    @Synchronized fun clear(context: Context) {
        prefs(context).edit().remove(KEY).apply()
    }

    fun rankingEvents(context: Context): List<JSONObject> = entries(context).asReversed().map {
        JSONObject().put("type", "search").put("title", it.query).put("topic", it.topic)
            .put("query", it.topic).put("url", "").put("at", it.at)
    }
}
