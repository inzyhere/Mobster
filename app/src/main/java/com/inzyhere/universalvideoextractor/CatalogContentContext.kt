package com.inzyhere.universalvideoextractor

import org.json.JSONObject

/**
 * Identity for a catalogue movie or a specific series episode.
 *
 * This is deliberately separate from generic feed-video metadata: a title or
 * playback URL is never used to guess an IMDb identity.
 */
internal data class CatalogContentContext(
    val imdbId: String,
    val contentType: String,
    val season: Int? = null,
    val episode: Int? = null
) {
    fun isValid(): Boolean {
        if (!Regex("tt[0-9]{7,10}").matches(imdbId)) return false
        return when (contentType) {
            "movie" -> season == null && episode == null
            "series" -> season != null && season > 0 && episode != null && episode > 0
            else -> false
        }
    }

    fun toJson(): JSONObject = JSONObject()
        .put("imdb_id", imdbId)
        .put("content_type", contentType)
        .put("season", season ?: JSONObject.NULL)
        .put("episode", episode ?: JSONObject.NULL)

    fun toJsonString(): String = if (isValid()) toJson().toString() else ""

    companion object {
        fun fromJson(value: JSONObject?): CatalogContentContext? {
            if (value == null) return null
            val context = CatalogContentContext(
                imdbId = value.optString("imdb_id").trim(),
                contentType = value.optString("content_type").trim().lowercase(),
                season = value.optInt("season").takeIf { !value.isNull("season") && it > 0 },
                episode = value.optInt("episode").takeIf { !value.isNull("episode") && it > 0 }
            )
            return context.takeIf { it.isValid() }
        }

        fun fromJsonString(raw: String): CatalogContentContext? {
            if (raw.isBlank() || raw.length > 1024) return null
            return fromJson(runCatching { JSONObject(raw) }.getOrNull())
        }
    }
}
