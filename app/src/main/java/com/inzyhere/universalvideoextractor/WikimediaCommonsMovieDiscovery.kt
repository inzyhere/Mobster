package com.inzyhere.universalvideoextractor

import android.content.Context
import android.net.Uri
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray

/** Uses Mobster's existing Commons videoinfo/transcode resolver. */
internal object WikimediaCommonsMovieDiscovery {
    data class Item(
        val id: String,
        val title: String,
        val mediaUrl: String,
        val sourceUrl: String,
        val thumbnailUrl: String,
        val creator: String,
        val licence: String,
        val licenceUrl: String,
        val description: String
    )

    suspend fun search(context: Context, query: String, limit: Int = 8): List<Item> =
        withContext(Dispatchers.IO) {
            val term = query.trim().take(120)
            require(term.isNotBlank()) { "Enter a title to search Wikimedia Commons." }
            ensureVidzapPython(context)
            val raw = Python.getInstance().getModule("feed_bridge")
                .callAttr("search_wikimedia_commons_catalogue_json", term, limit.coerceIn(1, 12))
                .toString()
            val array = JSONArray(raw)
            buildList {
                for (index in 0 until array.length()) {
                    val row = array.optJSONObject(index) ?: continue
                    val mediaUrl = trustedCommonsUrl(row.optString("webpage_url")) ?: continue
                    val thumbnail = trustedCommonsUrl(row.optString("thumbnail")).orEmpty()
                    val source = trustedCommonsUrl(row.optString("source_url", ""))
                        ?: "https://commons.wikimedia.org/"
                    val licenceUrl = trustedLicenceUrl(row.optString("license_url")).orEmpty()
                    add(Item(
                        id = row.optString("id").take(160),
                        title = row.optString("title").ifBlank { "Wikimedia Commons video" }.take(240),
                        mediaUrl = mediaUrl,
                        sourceUrl = source,
                        thumbnailUrl = thumbnail,
                        creator = row.optString("uploader").take(160),
                        licence = row.optString("license").take(100),
                        licenceUrl = licenceUrl,
                        description = row.optString("description").take(800)
                    ))
                }
            }
        }

    private fun trustedCommonsUrl(value: String): String? {
        val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return null
        val host = uri.host?.lowercase().orEmpty()
        if (!uri.scheme.equals("https", true) ||
            host !in setOf("upload.wikimedia.org", "commons.wikimedia.org") ||
            uri.userInfo != null || uri.port !in listOf(-1, 443)
        ) return null
        return uri.toString()
    }

    private fun trustedLicenceUrl(value: String): String? {
        val uri = runCatching { Uri.parse(value) }.getOrNull() ?: return null
        if (!uri.scheme.equals("https", true) ||
            uri.host?.lowercase() != "creativecommons.org" ||
            uri.userInfo != null || uri.port !in listOf(-1, 443)
        ) return null
        return uri.toString()
    }
}
