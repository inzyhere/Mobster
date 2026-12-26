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

    /** Only observed playback, never search impressions or guessed duration. */
    fun observedShort(url: String, observations: List<Observation>): Boolean =
        safeUrl(url) && observations.asSequence()
            .filter { it.url == url && it.type in setOf("watch_start", "watch_duration", "watch_complete") &&
                it.mediaType !in setOf("audio", "live", "image", "text") }
            .maxByOrNull { it.timestamp }?.surface == "shorts"
}
