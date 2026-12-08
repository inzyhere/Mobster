package com.inzyhere.universalvideoextractor

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

/**
 * Parsed, non-executable description of a Stremio source managed by Mobster.
 *
 * Parsing a manifest never installs or enables a source. Mobster controls the source registry;
 * end users cannot submit arbitrary add-on URLs.
 */
internal data class StremioAddonManifest(
    val manifestUrl: String,
    val id: String,
    val name: String,
    val version: String,
    val description: String?,
    val resources: Set<String>,
    val types: Set<String>,
    val catalogs: List<Catalog>
) {
    data class Catalog(
        val type: String,
        val id: String,
        val name: String,
        val extra: List<String>
    )

    val supportsCatalog: Boolean get() = "catalog" in resources && catalogs.isNotEmpty()
    val supportsMeta: Boolean get() = "meta" in resources
    val supportsStream: Boolean get() = "stream" in resources
    val supportsMovie: Boolean get() = "movie" in types
    val supportsSeries: Boolean get() = "series" in types
    val supportsAnime: Boolean get() = "anime" in types

    fun canBrowseCatalogue(): Boolean =
        supportsCatalog && supportsMeta && (supportsMovie || supportsSeries || supportsAnime)

    fun canResolveCatalogueContent(): Boolean =
        canBrowseCatalogue() && supportsStream

    companion object {
        private val safeId = Regex("[A-Za-z0-9._:-]{1,256}")
        private val safeType = Regex("[a-z][a-z0-9_-]{0,31}")

        /** Early syntactic check; DNS and connection peer validation are transport responsibilities. */
        fun isAllowedManifestUrl(raw: String): Boolean =
            StremioAddonNetworkPolicy.isAllowedHttpsUrl(raw)

        fun parse(manifestUrl: String, raw: String): StremioAddonManifest? {
            if (!isAllowedManifestUrl(manifestUrl) || raw.isBlank() || raw.length > 512 * 1024) return null
            val json = runCatching { JSONObject(raw) }.getOrNull() ?: return null
            val id = json.optString("id").trim()
            val name = json.optString("name").trim()
            val version = json.optString("version").trim()
            if (!safeId.matches(id) || name.isBlank() || name.length > 160 ||
                version.isBlank() || version.length > 64
            ) return null

            val resources = parseResources(json.optJSONArray("resources"))
            val types = parseStringSet(json.optJSONArray("types"), safeType)
            val catalogs = parseCatalogs(json.optJSONArray("catalogs"))
            if (resources.isEmpty()) return null

            return StremioAddonManifest(
                manifestUrl = manifestUrl,
                id = id,
                name = name,
                version = version,
                description = json.optString("description").trim()
                    .takeIf { it.isNotBlank() }?.take(500),
                resources = resources,
                types = types,
                catalogs = catalogs
            )
        }

        private fun parseResources(array: JSONArray?): Set<String> {
            if (array == null || array.length() > 64) return emptySet()
            val allowed = setOf("catalog", "meta", "stream", "subtitles")
            val result = linkedSetOf<String>()
            for (index in 0 until array.length()) {
                val value = array.opt(index)
                val resourceName = when (value) {
                    is String -> value
                    is JSONObject -> value.optString("name")
                    else -> ""
                }.trim().lowercase(Locale.ROOT)
                if (resourceName in allowed) result += resourceName
            }
            return result
        }

        private fun parseStringSet(array: JSONArray?, pattern: Regex): Set<String> {
            if (array == null || array.length() > 64) return emptySet()
            return buildSet {
                for (index in 0 until array.length()) {
                    val value = array.optString(index).trim().lowercase(Locale.ROOT)
                    if (pattern.matches(value)) add(value)
                }
            }
        }

        private fun parseCatalogs(array: JSONArray?): List<Catalog> {
            if (array == null || array.length() > 256) return emptyList()
            val result = ArrayList<Catalog>(array.length())
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                val type = item.optString("type").trim().lowercase(Locale.ROOT)
                val id = item.optString("id").trim()
                val name = item.optString("name").trim()
                if (type !in setOf("movie", "series", "anime") || !safeId.matches(id) ||
                    name.isBlank() || name.length > 160
                ) continue
                val extra = item.optJSONArray("extra")
                val extraNames = buildList {
                    if (extra != null && extra.length() <= 32) {
                        for (extraIndex in 0 until extra.length()) {
                            val extraItem = extra.optJSONObject(extraIndex) ?: continue
                            val extraName = extraItem.optString("name").trim()
                            if (safeType.matches(extraName)) add(extraName)
                        }
                    }
                }
                result += Catalog(type, id, name, extraNames)
            }
            return result
        }
    }
}
