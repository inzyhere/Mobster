package com.inzyhere.universalvideoextractor

import java.net.URI

/** Canonical social URL identity only; never create a playback renderer from this value. */
internal fun socialEmbed(page: String): String? {
    val url = runCatching { URI(page) }.getOrNull() ?: return null
    if (url.scheme != "https" || url.rawUserInfo != null || url.port !in setOf(-1,443)) return null
    val path = url.rawPath?.trimEnd('/') ?: return null
    return when (url.host?.lowercase()?.removePrefix("www.")) {
        "instagram.com" -> {
            val code = Regex("/(?:[A-Za-z0-9_.]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]{1,64})")
                .matchEntire(path)?.groupValues?.get(1) ?: return null
            "https://www.instagram.com/p/$code/embed/"
        }
        "facebook.com", "m.facebook.com" -> {
            val id = if (path == "/watch" || path == "/video.php")
                url.rawQuery.orEmpty().split('&').filter { it.startsWith("v=") }.singleOrNull()
                    ?.removePrefix("v=")?.takeIf { it.matches(Regex("[0-9]{1,25}")) }
            else Regex("/(?:reel|(?:[A-Za-z0-9._-]+/)?videos)/([0-9]{1,25})").matchEntire(path)?.groupValues?.get(1)
            if (id == null) return null
            "https://www.facebook.com/plugins/video.php?href=https%3A%2F%2Fwww.facebook.com%2Fwatch%2F%3Fv%3D$id&show_text=false"
        }
        "x.com", "twitter.com", "mobile.twitter.com" -> {
            val id = Regex("/(?:[A-Za-z0-9_]{1,15}|i/web)/status/([0-9]{1,22})(?:/video/[1-4])?")
                .matchEntire(path)?.groupValues?.get(1) ?: return null
            "https://platform.twitter.com/embed/Tweet.html?id=$id&dnt=true"
        }
        else -> null
    }
}
