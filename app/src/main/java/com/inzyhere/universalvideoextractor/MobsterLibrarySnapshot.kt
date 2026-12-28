package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject

/** Private library presentation snapshot, memory-only and account generation fenced by caller. */
internal object MobsterLibrarySnapshot {
    data class Row(val url: String, val title: String, val thumbnail: String,
                   val uploader: String, val platform: String, val watchedAt: Long)
    data class Page(val rows: List<Row>, val cursor: String?, val remoteRevision: Long,
                    val artworkIncomplete: Boolean)
    fun encode(rows: List<Row>, cursor: String?, remoteRevision: Long,
               safeReference: (String) -> Boolean, safeArtwork: (String) -> String): String? {
        if (rows.size > 100 || (cursor?.length ?: 0) > 256) return null
        var incomplete = false
        val array = JSONArray()
        for (row in rows) {
            // Never silently remove unknown entries or retain signed/direct video URLs.
            if (row.url.length > 2048 || !safeReference(row.url) || row.title.length > 300 ||
                row.uploader.length > 200 || row.platform.length > 80 || row.watchedAt < 0) return null
            val artwork = safeArtwork(row.thumbnail)
            if (row.thumbnail.isNotEmpty() && artwork != row.thumbnail) incomplete = true
            array.put(JSONObject().put("url", row.url).put("title", row.title).put("thumbnail", artwork)
                .put("uploader", row.uploader).put("platform", row.platform).put("watchedAt", row.watchedAt))
        }
        return JSONObject().put("items", array).put("cursor", cursor ?: JSONObject.NULL)
            .put("remoteRevision", remoteRevision).put("artworkIncomplete", incomplete).toString()
    }
    fun decode(value: String): Page? = runCatching {
        val data = JSONObject(value)
        val rows = data.getJSONArray("items")
        Page(List(rows.length()) { index -> rows.getJSONObject(index).let {
            Row(it.getString("url"), it.getString("title"), it.getString("thumbnail"),
                it.getString("uploader"), it.getString("platform"), it.getLong("watchedAt"))
        } }, data.optString("cursor").takeUnless { data.isNull("cursor") || it.isBlank() },
            data.getLong("remoteRevision"), data.optBoolean("artworkIncomplete"))
    }.getOrNull()
}
