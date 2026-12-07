package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import java.net.URI
import java.net.URLEncoder
import java.nio.charset.StandardCharsets
import java.util.Locale

/**
 * Stremio catalogue protocol adapter for Mobster-maintained sources.
 *
 * There is deliberately no public add-on installation surface: callers obtain
 * source URLs only from the app's own trusted source registry. This class builds
 * protocol requests and parses responses; it does not expose arbitrary URL entry.
 */
internal object StremioCatalogApi {
    data class CatalogItem(
        val id: String,
        val type: String,
        val name: String,
        val poster: String?,
        val background: String?,
        val description: String?,
        val releaseInfo: String?,
        val imdbRating: String?
    )

    data class Episode(
        val id: String,
        val title: String,
        val season: Int?,
        val episode: Int?,
        val released: String?,
        val thumbnail: String?
    )

    data class Metadata(
        val id: String,
        val type: String,
        val name: String,
        val poster: String?,
        val background: String?,
        val description: String?,
        val releaseInfo: String?,
        val videos: List<Episode>
    )

    data class Stream(
        val name: String?,
        val title: String?,
        val url: String?,
        val externalUrl: String?
    )

    data class Extra(val name: String, val value: String)

    fun catalogUrl(manifestUrl: String, type: String, catalogId: String, extras: List<Extra> = emptyList()): String {
        requireContentType(type)
        requireSafeId(catalogId)
        require(extras.size <= 16) { "Too many catalogue filters" }
        val query = extras.joinToString("&") { extra ->
            require(extra.name.matches(Regex("[A-Za-z][A-Za-z0-9_-]{0,31}")))
            require(extra.value.isNotBlank() && extra.value.length <= 256)
            "${encode(extra.name)}=${encode(extra.value)}"
        }
        return endpoint(manifestUrl, "/catalog/$type/${encodePathSegment(catalogId)}.json", query)
    }

    fun metadataUrl(manifestUrl: String, type: String, metaId: String): String {
        requireContentType(type)
        requireSafeId(metaId)
        return endpoint(manifestUrl, "/meta/$type/${encodePathSegment(metaId)}.json")
    }

    fun streamsUrl(manifestUrl: String, type: String, streamVideoId: String): String {
        requireContentType(type)
        requireSafeId(streamVideoId)
        return endpoint(manifestUrl, "/stream/$type/${encodePathSegment(streamVideoId)}.json")
    }

    fun parseCatalog(raw: String, expectedType: String): List<CatalogItem> {
        requireContentType(expectedType)
        val root = parseRoot(raw)
        val metas = root.optJSONArray("metas") ?: JSONArray()
        require(metas.length() <= MAX_ITEMS) { "Catalogue contains too many items" }
        return buildList {
            for (index in 0 until metas.length()) {
                val item = metas.optJSONObject(index) ?: continue
                val id = item.optString("id").trim()
                val type = item.optString("type", expectedType).trim().lowercase(Locale.ROOT)
                val name = item.optString("name").trim()
                if (!SAFE_ID.matches(id) || type != expectedType || name.isBlank() || name.length > 300) continue
                add(CatalogItem(
                    id = id,
                    type = type,
                    name = name,
                    poster = safeImageUrl(item.optString("poster")),
                    background = safeImageUrl(item.optString("background")),
                    description = item.optString("description").takeIf(String::isNotBlank)?.take(4_000),
                    releaseInfo = item.optString("releaseInfo").takeIf(String::isNotBlank)?.take(80),
                    imdbRating = item.optString("imdbRating").takeIf(String::isNotBlank)?.take(16)
                ))
            }
        }
    }

    fun parseMetadata(raw: String, expectedType: String, expectedId: String): Metadata? {
        requireContentType(expectedType)
        requireSafeId(expectedId)
        val root = parseRoot(raw)
        val item = root.optJSONObject("meta") ?: return null
        val id = item.optString("id").trim()
        val type = item.optString("type").trim().lowercase(Locale.ROOT)
        val name = item.optString("name").trim()
        if (id != expectedId || type != expectedType || name.isBlank() || name.length > 300) return null

        val videosJson = item.optJSONArray("videos") ?: JSONArray()
        require(videosJson.length() <= MAX_ITEMS) { "Metadata contains too many episodes" }
        val videos = buildList {
            for (index in 0 until videosJson.length()) {
                val video = videosJson.optJSONObject(index) ?: continue
                val videoId = video.optString("id").trim()
                val title = video.optString("title").trim()
                if (!SAFE_ID.matches(videoId) || title.isBlank() || title.length > 300) continue
                add(Episode(
                    id = videoId,
                    title = title,
                    season = video.optInt("season").takeIf { video.has("season") && !video.isNull("season") && it > 0 },
                    episode = video.optInt("episode").takeIf { video.has("episode") && !video.isNull("episode") && it > 0 },
                    released = video.optString("released").takeIf(String::isNotBlank)?.take(64),
                    thumbnail = safeImageUrl(video.optString("thumbnail"))
                ))
            }
        }
        return Metadata(
            id = id,
            type = type,
            name = name,
            poster = safeImageUrl(item.optString("poster")),
            background = safeImageUrl(item.optString("background")),
            description = item.optString("description").takeIf(String::isNotBlank)?.take(8_000),
            releaseInfo = item.optString("releaseInfo").takeIf(String::isNotBlank)?.take(80),
            videos = videos
        )
    }

    fun parseStreams(raw: String): List<Stream> {
        val streams = parseRoot(raw).optJSONArray("streams") ?: JSONArray()
        require(streams.length() <= MAX_ITEMS) { "Stream response contains too many entries" }
        return buildList {
            for (index in 0 until streams.length()) {
                val item = streams.optJSONObject(index) ?: continue
                val url = item.optString("url").takeIf(::isSafeHttpsResource)
                val externalUrl = item.optString("externalUrl").takeIf(::isSafeHttpsResource)
                if (url == null && externalUrl == null) continue
                add(Stream(
                    name = item.optString("name").takeIf(String::isNotBlank)?.take(120),
                    title = item.optString("title").takeIf(String::isNotBlank)?.take(500),
                    url = url,
                    externalUrl = externalUrl
                ))
            }
        }
    }

    private fun endpoint(manifestUrl: String, path: String, query: String? = null): String {
        require(StremioAddonNetworkPolicy.isAllowedHttpsUrl(manifestUrl)) {
            "Source URL is not allowed"
        }
        val manifest = URI(manifestUrl)
        val endpoint = URI(
            "https", null, manifest.host, 443, path, query, null
        ).toASCIIString()
        check(StremioAddonNetworkPolicy.isAllowedHttpsUrl(endpoint)) {
            "Generated source endpoint is not allowed"
        }
        return endpoint
    }

    private fun parseRoot(raw: String): JSONObject {
        require(raw.isNotBlank() && raw.length <= MAX_RESPONSE_CHARS) { "Invalid Stremio response size" }
        return JSONObject(raw)
    }

    private fun safeImageUrl(raw: String): String? =
        raw.takeIf { it.isNotBlank() && it.length <= 2_048 && isSafeHttpsResource(it) }

    private fun isSafeHttpsResource(raw: String): Boolean {
        if (raw.isBlank() || raw.length > 2_048) return false
        val uri = runCatching { URI(raw) }.getOrNull() ?: return false
        return uri.scheme.equals("https", true) &&
            uri.userInfo == null && uri.fragment == null &&
            uri.port in listOf(-1, 443) &&
            uri.host?.let { host ->
                host.contains('.') && !host.contains(':') &&
                    !host.matches(Regex("\\d{1,3}(?:\\.\\d{1,3}){3}")) &&
                    !host.equals("localhost", true) && !host.endsWith(".local", true) &&
                    !host.endsWith(".internal", true)
            } == true
    }

    private fun requireContentType(type: String) {
        require(type == "movie" || type == "series") { "Unsupported catalogue content type" }
    }

    private fun requireSafeId(value: String) {
        require(SAFE_ID.matches(value)) { "Invalid Stremio identifier" }
    }

    private fun encode(value: String): String =
        URLEncoder.encode(value, StandardCharsets.UTF_8.name()).replace("+", "%20")

    private fun encodePathSegment(value: String): String = encode(value)

    private val SAFE_ID = Regex("[A-Za-z0-9._:-]{1,256}")
    private const val MAX_ITEMS = 1_000
    private const val MAX_RESPONSE_CHARS = 2 * 1024 * 1024
}
