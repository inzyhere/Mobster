package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject

/** Bounded presentation-only cached search matches. Never stores a playback grant,
 * provider continuation, or query string inside the cached payload. */
internal object MobsterSearchSnapshot {
    data class Row(val id: String, val title: String, val url: String, val domain: String,
                   val thumbnail: String, val creator: String, val duration: Int, val publishedAtMillis: Long?)
    fun encode(rows: List<Row>, safePage: (String) -> Boolean, safeArtwork: (String) -> String): String? {
        val array = JSONArray()
        for (row in rows.asSequence().filter { safePage(it.url) }.take(60)) {
            if (!row.id.matches(Regex("[0-9a-f]{64}")) || row.title.length > 300 || row.url.length > 2048 ||
                row.domain.length > 253 || row.creator.length > 200 || row.duration < 0) continue
            array.put(JSONObject().put("id",row.id).put("title",row.title).put("url",row.url)
                .put("domain",row.domain).put("thumbnail",safeArtwork(row.thumbnail)).put("creator",row.creator)
                .put("duration",row.duration).put("publishedAtMillis",row.publishedAtMillis ?: JSONObject.NULL))
        }
        return if (array.length() == 0) null else array.toString()
    }
    fun decode(value: String): List<Row> = runCatching {
        val array = JSONArray(value)
        List(array.length()) { i -> array.getJSONObject(i).let {
            Row(it.getString("id"),it.getString("title"),it.getString("url"),it.getString("domain"),
                it.getString("thumbnail"),it.getString("creator"),it.getInt("duration"),
                if (it.isNull("publishedAtMillis")) null else it.getLong("publishedAtMillis"))
        } }
    }.getOrDefault(emptyList())
}
