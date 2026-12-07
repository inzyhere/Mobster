package com.inzyhere.universalvideoextractor

import android.net.Uri
import org.json.JSONObject

/**
 * Stable Stremio catalogue identity for one movie or one concrete episode.
 *
 * Stremio catalogue/meta IDs and stream video IDs are protocol IDs, not
 * necessarily IMDb IDs. Keep both values instead of synthesizing an ID from
 * a title, season, episode, or URL.
 */
internal data class CatalogContentContext(
    val addonManifestUrl: String,
    val metaId: String,
    val streamVideoId: String,
    val contentType: String,
    val season: Int? = null,
    val episode: Int? = null
) {
    fun isValid(): Boolean {
        val manifest = runCatching { Uri.parse(addonManifestUrl) }.getOrNull() ?: return false
        if (!manifest.scheme.equals("https", true) ||
            manifest.host.isNullOrBlank() ||
            manifest.userInfo != null ||
            manifest.fragment != null
        ) return false
        if (addonManifestUrl.length > 2048) return false
        if (!Regex("[A-Za-z0-9._:-]{1,256}").matches(metaId)) return false
        if (!Regex("[A-Za-z0-9._:-]{1,256}").matches(streamVideoId)) return false
        return when (contentType) {
            "movie" -> season == null && episode == null
            "series" -> season != null && season > 0 && episode != null && episode > 0
            else -> false
        }
    }

    fun toJson(): JSONObject = JSONObject()
        .put("addon_manifest_url", addonManifestUrl)
        .put("meta_id", metaId)
        .put("stream_video_id", streamVideoId)
        .put("content_type", contentType)
        .put("season", season ?: JSONObject.NULL)
        .put("episode", episode ?: JSONObject.NULL)

    fun toJsonString(): String = if (isValid()) toJson().toString() else ""

    companion object {
        fun fromJson(value: JSONObject?): CatalogContentContext? {
            if (value == null) return null
            val context = CatalogContentContext(
                addonManifestUrl = value.optString("addon_manifest_url").trim(),
                metaId = value.optString("meta_id").trim(),
                streamVideoId = value.optString("stream_video_id").trim(),
                contentType = value.optString("content_type").trim().lowercase(),
                season = value.optInt("season").takeIf { !value.isNull("season") && it > 0 },
                episode = value.optInt("episode").takeIf { !value.isNull("episode") && it > 0 }
            )
            return context.takeIf { it.isValid() }
        }

        fun fromJsonString(raw: String): CatalogContentContext? {
            if (raw.isBlank() || raw.length > 4096) return null
            return fromJson(runCatching { JSONObject(raw) }.getOrNull())
        }
    }
}
