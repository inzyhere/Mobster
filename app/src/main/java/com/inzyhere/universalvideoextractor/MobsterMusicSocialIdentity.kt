package com.inzyhere.universalvideoextractor

import java.net.URI
import java.util.UUID

/** Map a music occurrence to the same stable identity used by community comments.
 * Never send local files, signed delivery URLs, or private player credentials. */
internal fun musicSocialReference(media: String, local: Boolean, apiBase: String): String? {
    if (local || media.length !in 1..2048) return null
    if (media.startsWith("mobster-audio:")) {
        val raw = media.removePrefix("mobster-audio:")
        val id = runCatching { UUID.fromString(raw).toString() }.getOrNull()?.takeIf { it == raw } ?: return null
        if (!apiBase.startsWith("https://")) return null
        return apiBase.trimEnd('/') + "/v1/community/assets/" + id
    }
    // The same upload can arrive from a native post rather than the music
    // catalogue. Retain the post identity (not its attachment's ID).
    if (apiBase.startsWith("https://")) {
        for (kind in listOf("assets", "media")) {
            val prefix = apiBase.trimEnd('/') + "/v1/community/$kind/"
            if (media.startsWith(prefix)) {
                val raw = media.removePrefix(prefix)
                return media.takeIf { runCatching { UUID.fromString(raw).toString() == raw }.getOrDefault(false) }
            }
        }
    }
    val uri = runCatching { URI(media) }.getOrNull() ?: return null
    val host = uri.host?.lowercase(java.util.Locale.ROOT)?.removePrefix("www.") ?: return null
    if (uri.scheme != "https" || uri.rawUserInfo != null || uri.port !in setOf(-1, 443) || uri.rawFragment != null) return null
    // Only known stable provider page forms; no arbitrary audio stream URLs.
    val path = uri.rawPath.orEmpty()
    val query = uri.rawQuery
    if (query == null && host == "upload.wikimedia.org") {
        // Wikimedia supplies original public audio derivatives; convert only
        // the known original-file structure to its public metadata page.
        val file = Regex("/wikipedia/commons/[a-f0-9]/[a-f0-9]{2}/([^/]+)")
            .matchEntire(path)?.groupValues?.get(1) ?: return null
        val decoded = runCatching { URI("https://commons.wikimedia.org/" + file).path.removePrefix("/") }.getOrNull()
            ?: return null
        if (decoded.any { it in "/\\?#" || it.isISOControl() } ||
            !Regex("(?i).+\\.(mp3|ogg|opus|wav|flac|m4a|oga)").matches(decoded)) return null
        return "https://commons.wikimedia.org/wiki/File:" + file
    }
    val allowed = when (host) {
        "youtube.com", "m.youtube.com", "music.youtube.com" ->
            (path == "/watch" && query?.matches(Regex("v=[A-Za-z0-9_-]{11}")) == true) ||
                (query == null && path.matches(Regex("/(shorts|live|embed)/[A-Za-z0-9_-]{11}/?")))
        "youtu.be" -> query == null && path.matches(Regex("/[A-Za-z0-9_-]{11}/?"))
        "archive.org" -> query == null && path.matches(Regex("/details/[A-Za-z0-9_.-]{1,128}/?"))
        "soundcloud.com" -> {
            val reserved = setOf("discover", "search", "stream", "charts", "you", "upload", "settings",
                "terms", "pages", "stations", "tracks", "sets", "albums", "reposts", "likes",
                "popular-tracks", "followers", "following")
            query == null && path.matches(Regex("/[A-Za-z0-9_-]{1,128}/[A-Za-z0-9_-]{1,128}/?")) &&
                path.trim('/').split('/').none { it.lowercase(java.util.Locale.ROOT) in reserved }
        }
        "commons.wikimedia.org" -> query == null && uri.path.orEmpty().matches(
            Regex("(?i)/wiki/File:[^/\\\\?#]+\\.(mp3|ogg|opus|wav|flac|m4a|oga)"))
        else -> if (host.endsWith(".bandcamp.com")) query == null &&
            host.removeSuffix(".bandcamp.com").matches(Regex("[a-z0-9-]{1,63}")) &&
            path.matches(Regex("/track/[A-Za-z0-9_-]{1,128}/?"))
        else query == null && host.contains('.') && !host.endsWith(".local") &&
            !host.matches(Regex("[0-9.]+")) &&
            path.matches(Regex("/videos/(watch|embed)/[0-9a-fA-F-]{36}/?"))
    }
    return media.takeIf { allowed }
}
