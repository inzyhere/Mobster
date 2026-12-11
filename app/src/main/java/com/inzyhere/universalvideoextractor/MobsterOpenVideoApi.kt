package com.inzyhere.universalvideoextractor

import java.net.URI
import java.util.UUID
import org.json.JSONObject

/** No media URL or playback grant can be represented by this type. */
internal data class MobsterOpenVideo(
    val id: String, val title: String, val creator: String,
    val sourcePage: String, val license: String, val liveState: String
)

internal object MobsterOpenVideoApi {
    data class Page(val items: List<MobsterOpenVideo>, val next: MobsterProviderFeedApi.Continuation?)

    internal fun safeSourcePage(value: String): Boolean {
        if (value.length !in 1..2048 || value.any { it.isWhitespace() || it.isISOControl() || it == '\\' }) return false
        val uri = runCatching { URI(value) }.getOrNull() ?: return false
        val host = uri.host?.lowercase(java.util.Locale.ROOT) ?: return false
        return uri.scheme == "https" && uri.rawUserInfo == null && uri.port in listOf(-1, 443) &&
            uri.rawPath.orEmpty().startsWith("/") && uri.rawQuery == null && uri.rawFragment == null &&
            host.matches(Regex("[a-z0-9.-]{1,253}")) && "." in host &&
            host.substringAfterLast('.').any { it in 'a'..'z' } &&
            !host.endsWith(".") && listOf(".localhost", ".local", ".internal", ".test",
                ".invalid", ".onion", ".lan").none { host.endsWith(it) }
    }

    internal fun eligibleState(source: MobsterProviderFeedApi.Source, state: String): Boolean =
        when (source) {
            MobsterProviderFeedApi.Source.HOME_VIDEO -> state == "none"
            MobsterProviderFeedApi.Source.LIVE_VIDEO -> state in setOf("live", "upcoming")
            else -> false
        }

    internal fun parse(row: JSONObject, source: MobsterProviderFeedApi.Source): MobsterOpenVideo? {
        if (row.optString("provider") != "peertube" || row.optString("mediaType") != "video" ||
            row.optString("playbackPolicy") != "source_page_only" || row.opt("licenseVerified") != false ||
            row.optString("availabilityState") != "unknown") return null
        val id = row.optString("id")
        if (!id.startsWith("peertube:")) return null
        val uuid = id.removePrefix("peertube:")
        if (runCatching { UUID.fromString(uuid).toString() }.getOrNull() != uuid) return null
        val page = row.optString("sourcePage")
        val title = row.optString("title").trim().take(300)
        val license = row.optString("license")
        val liveState = row.optString("liveState")
        if (!safeSourcePage(page) || title.isBlank() || license !in setOf("by", "by-sa", "public-domain") ||
            !eligibleState(source, liveState)) return null
        return MobsterOpenVideo(id, title, row.optString("creator").trim().take(160), page, license, liveState)
    }

    suspend fun page(source: MobsterProviderFeedApi.Source, owner: String?, query: String,
                     cursor: MobsterProviderFeedApi.Continuation? = null): Page {
        require(source != MobsterProviderFeedApi.Source.OPEN_MUSIC)
        val result = MobsterProviderFeedApi.page(source, owner, query, cursor)
        val rows = result.rows
        return Page((0 until rows.length()).mapNotNull { i ->
            rows.optJSONObject(i)?.let { parse(it, source) }
        }.distinctBy { it.id }, result.next)
    }
}
