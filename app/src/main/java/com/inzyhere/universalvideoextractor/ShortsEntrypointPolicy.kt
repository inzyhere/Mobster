package com.inzyhere.universalvideoextractor

import java.net.URI

internal object ShortsEntrypointPolicy {
    data class Observation(val url: String, val type: String, val surface: String,
                           val timestamp: Long, val mediaType: String = "")

    fun safeUrl(value: String): Boolean {
        if (value.length !in 1..2048 || value.any { it.isWhitespace() || it.isISOControl() || it == '\\' })
            return false
        val parsed = runCatching { URI(value) }.getOrNull() ?: return false
        return parsed.scheme in setOf("http", "https") && !parsed.host.isNullOrBlank() &&
            parsed.rawUserInfo == null && (parsed.port == -1 || parsed.port in 1..65535)
    }

    /** Local media is admitted only after a user selects a readable video file. */
    fun localUri(value: String): Boolean {
        if (value.length !in 1..2048 || value.any { it.isISOControl() || it == '\\' }) return false
        val parsed = runCatching { URI(value) }.getOrNull() ?: return false
        if (parsed.rawUserInfo != null || parsed.rawFragment != null) return false
        return when (parsed.scheme) {
            "content" -> !parsed.rawAuthority.isNullOrBlank() && !parsed.rawPath.isNullOrBlank()
            "file" -> parsed.rawAuthority.isNullOrEmpty() && parsed.path.orEmpty().startsWith("/")
            else -> false
        }
    }

    fun canonicalShort(value: String): Boolean {
        if (!safeUrl(value)) return false
        val uri = runCatching { URI(value) }.getOrNull() ?: return false
        val host = uri.host?.lowercase(java.util.Locale.ROOT)?.removePrefix("www.")
        val path = uri.path.orEmpty()
        return when (host) {
            "youtube.com", "m.youtube.com" -> path.matches(Regex("/shorts/[A-Za-z0-9_-]{11}/?"))
            "instagram.com", "m.instagram.com" -> path.matches(Regex("/reels?/[A-Za-z0-9_-]+/?"))
            "facebook.com", "m.facebook.com", "web.facebook.com" -> path.matches(Regex("/reel/[0-9]+/?"))
            "tiktok.com", "m.tiktok.com" -> path.matches(Regex("/@[^/]+/video/[0-9]+/?"))
            "twitch.tv", "m.twitch.tv" -> path.contains("/clip/")
            "clips.twitch.tv" -> path.length > 1
            "kick.com" -> path.contains("/clip/") || path.contains("/clips/")
            else -> false
        }
    }

    fun routeShort(url: String, explicit: Boolean?, duration: Int, observed: Boolean, live: Boolean, audio: Boolean, width: Int = 0, height: Int = 0): Boolean {
        if (live || audio || !safeUrl(url)) return false
        MobsterMediaSurfacePolicy.measuredShort(duration.toLong() * 1000L, width, height)?.let { return it }
        if (explicit != null) return explicit
        return canonicalShort(url) || observed
    }

    /** Only observed playback, never search impressions or guessed duration. */
    fun observedShort(url: String, observations: List<Observation>): Boolean =
        safeUrl(url) && observations.asSequence()
            .filter { it.url == url && it.type in setOf("watch_start", "watch_duration", "watch_complete") &&
                it.mediaType !in setOf("audio", "live", "image", "text") }
            .maxByOrNull { it.timestamp }?.surface == "shorts"
}
