package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray

/** Uses Mobster's existing federated PeerTube resolver/search bridge. */
internal object PeerTubeMovieDiscovery {
    data class Item(
        val id: String,
        val title: String,
        val url: String,
        val thumbnailUrl: String,
        val channel: String,
        val licence: String,
        val durationSeconds: Long
    )

    suspend fun search(context: Context, query: String, limit: Int = 8): List<Item> =
        withContext(Dispatchers.IO) {
            val term = query.trim().take(120)
            require(term.isNotBlank()) { "Enter a title to search PeerTube." }
            ensureVidzapPython(context)
            val raw = Python.getInstance().getModule("feed_bridge")
                .callAttr("search_peertube_catalogue_json", term, limit.coerceIn(1, 12))
                .toString()
            val array = JSONArray(raw)
            buildList {
                for (index in 0 until array.length()) {
                    val row = array.optJSONObject(index) ?: continue
                    if (row.optBoolean("is_live", false)) continue
                    val url = trustedHttpsUrl(row.optString("webpage_url")) ?: continue
                    val thumbnail = trustedHttpsUrl(row.optString("thumbnail")).orEmpty()
                    add(Item(
                        id = row.optString("id").take(160),
                        title = row.optString("title").ifBlank { "PeerTube video" }.take(240),
                        url = url,
                        thumbnailUrl = thumbnail,
                        channel = row.optString("uploader").take(160),
                        licence = row.optString("license").take(100),
                        durationSeconds = row.optLong("duration", 0L).coerceAtLeast(0L)
                    ))
                }
            }
        }

    private fun trustedHttpsUrl(value: String): String? {
        val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return null
        val host = uri.host?.lowercase().orEmpty()
        if (!uri.scheme.equals("https", true) || host.isBlank() ||
            uri.userInfo != null || uri.port !in listOf(-1, 443) ||
            host == "localhost" || host.endsWith(".localhost") ||
            host.endsWith(".local") || host.endsWith(".internal")
        ) return null
        return uri.toString()
    }
}
