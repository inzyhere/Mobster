package com.inzyhere.universalvideoextractor

import android.content.Context
import org.json.JSONArray

/** Small, device-local list of explicitly selected radio seeds, separated by account. */
internal object MobsterInnerTubeSeeds {
    private const val PREFS = "mobster_innertube_radio"
    private const val KEY = "seeds"
    private val validId = Regex("[A-Za-z0-9_-]{11}")

    private fun prefs(context: Context, owner: String?) =
        if (owner != null) mobsterAccountPreferences(context, PREFS, "native_" + owner)
        else mobsterAccountPreferences(context, PREFS)

    fun read(context: Context, owner: String?): List<String> =
        runCatching {
            val array = JSONArray(prefs(context, owner).getString(KEY, "[]"))
            (0 until minOf(array.length(), 2)).map { array.optString(it) }
                .filter { validId.matches(it) }.distinct()
        }.getOrDefault(emptyList())

    fun add(context: Context, owner: String?, url: String): List<String> {
        if (MobsterSession.accountId.value != owner) return emptyList()
        val id = MobsterPlaybackRouter.youtubeVideoId(url)?.takeIf { validId.matches(it) }
            ?: return read(context, owner)
        val updated = (listOf(id) + read(context, owner)).distinct().take(2)
        prefs(context, owner).edit().putString(KEY, JSONArray(updated).toString()).apply()
        return updated
    }

    fun clear(context: Context, owner: String?) {
        if (MobsterSession.accountId.value == owner) prefs(context, owner).edit().remove(KEY).apply()
    }
}
