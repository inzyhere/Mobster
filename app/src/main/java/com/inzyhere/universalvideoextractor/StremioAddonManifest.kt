package com.inzyhere.universalvideoextractor

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

/**
 * Parsed, non-executable description of a user-configured Stremio add-on.
 *
 * Parsing a manifest never enables the add-on or makes a network request.
 * Network policy, redirect checks and user consent belong to the transport layer.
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

    fun canResolveCatalogueContent(): Boolean =
        supportsCatalog && supportsMeta && supportsStream && (supportsMovie || supportsSeries)

    companion object {
        private val safeId = Regex("[A-Za-z0-9._:-]{1,256}")
        private val safeType = Regex("[a-z][a-z0-9_-]{0,31}")

        /**
         * Accept only HTTPS host-based manifest URLs. This is an early syntactic
         * guard, not a substitute for DNS/IP and redirect validation at request time.
         */
        fun isAllowedManifestUrl(raw: String): Boolean {
            if (raw.isBlank() || raw.length > 2048 || raw.any { it.isWhitespace() || it.isISOControl() }) {
                return false
            }
            val uri = runCatching { Uri.parse(raw) }.getOrNull() ?: return false
            val host = uri.host?.lowercase(Locale.ROOT)?.removeSuffix(".") ?: return false
            if (!uri.scheme.equals("https", ignoreCase = true)) return false
            if (uri.userInfo != null || uri.fragment != null || uri.port !in listOf(-1, 443)) return false
            if (host == "localhost" || host.endsWith(".localhost") ||
                host.endsWith(".local") || host.endsWith(".internal") ||
                host.endsWith(".test") || host.endsWith(".invalid")
            ) return false
            // Reject IPv4/IPv6 literals here; transport must resolve and validate DNS.
            if (host.startsWith("[") || host.contains(":") ||
                host.matches(Regex("\\d{1,3}(?:\\.\\d{1,3}){3}"))
            ) return false
            if (!host.contains('.') || host.length > 253) return false
            return host.split('.').all { label ->
                label.length in 1..63 &&
                    label.first().isLetterOrDigit() &&
                    label.last().isLetterOrDigit() &&
                    label.all { it.isLetterOrDigit() || it == '-' }
            }
        }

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
                if (type !in setOf("movie", "series") || !safeId.matches(id) ||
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
