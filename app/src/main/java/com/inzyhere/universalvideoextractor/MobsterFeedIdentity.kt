package com.inzyhere.universalvideoextractor

import java.net.URI

internal object MobsterFeedIdentity {
    fun key(raw: String): String {
        val uri = runCatching { URI(raw) }.getOrNull() ?: return raw
        val host = uri.host?.lowercase()?.removePrefix("www.") ?: return raw
        val path = uri.path.orEmpty()
        val embed = socialEmbed(raw)
        if (embed != null) {
            val clip = if (host in setOf("x.com", "twitter.com", "mobile.twitter.com"))
                Regex("/video/([1-4])/?$").find(path)?.value?.trimEnd('/').orEmpty() else ""
            return embed + clip
        }
        val id = when {
            host == "youtu.be" -> path.trim('/').takeIf { '/' !in it }
            host in setOf("youtube.com", "m.youtube.com", "music.youtube.com") ->
                when {
                    path == "/watch" -> uri.rawQuery.orEmpty().split('&').firstOrNull { it.startsWith("v=") }?.substringAfter('=')
                    path.startsWith("/shorts/") || path.startsWith("/embed/") || path.startsWith("/live/") ->
                        path.substringAfter('/', "").substringAfter('/', "").trim('/')
                    else -> null
                }
            else -> null
        }
        if (id != null && id.matches(Regex("[A-Za-z0-9_-]{11}"))) return "youtube:" + id
        // Preserve query identity and case for unknown sources, including signed URLs.
        return raw
    }

    fun <T> merge(existing: List<T>, incoming: List<T>, identity: (T) -> String): List<T> =
        (existing + incoming).distinctBy(identity)

    fun noGrowth(previous: Int, current: Int, oldCount: Int): Int =
        if (current > previous) 0 else (oldCount + 1).coerceAtMost(3)
}
