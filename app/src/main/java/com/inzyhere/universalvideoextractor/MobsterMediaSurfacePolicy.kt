package com.inzyhere.universalvideoextractor

import java.net.URI
import java.util.Locale

/** Use display dimensions and duration; canonical short URLs are explicit evidence. */
internal object MobsterMediaSurfacePolicy {
    fun shortCandidate(url: String, duration: Int, width: Int = 0, height: Int = 0): Boolean {
        if (duration !in 0..180) return false
        val uri = runCatching { URI(url) }.getOrNull()
        val host = uri?.host.orEmpty().lowercase(Locale.ROOT)
        val path = uri?.path.orEmpty().lowercase(Locale.ROOT)
        fun hostIs(domain: String) = host == domain || host.endsWith(".$domain")
        val explicit = path.contains("/shorts/") || path.contains("/reel/") ||
            path.contains("/reels/") ||
            (hostIs("tiktok.com") && path.contains("/video/")) ||
            (hostIs("twitch.tv") && (path.contains("/clip/") || host.startsWith("clips."))) ||
            (hostIs("kick.com") && (path.contains("/clip/") || path.contains("/clips/")))
        return explicit || (duration in 1..180 && width in 1..16384 &&
            height in 1..16384 && height > width)
    }

    /** Native server classification is explicit; legacy rows may include dimensions. */
    fun nativeShort(durationMs: Long, explicit: Boolean, width: Int, height: Int): Boolean =
        durationMs in 0L..180_000L && (explicit ||
            (durationMs > 0L && width in 1..16384 && height in 1..16384 && height > width))
}
