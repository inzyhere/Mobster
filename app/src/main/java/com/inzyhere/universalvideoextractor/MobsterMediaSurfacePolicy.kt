package com.inzyhere.universalvideoextractor

/** Duration alone does not identify a short-form video. */
internal object MobsterMediaSurfacePolicy {
    fun shortCandidate(url: String, duration: Int, width: Int = 0, height: Int = 0): Boolean {
        if (duration > 180 || duration < 0) return false
        val hasDimensions = width in 1..16384 && height in 1..16384
        if (hasDimensions && width >= height) return false
        val path = runCatching { java.net.URI(url).path.orEmpty().lowercase(java.util.Locale.ROOT) }.getOrDefault("")
        val explicit = path.contains("/shorts/") || path.contains("/reel/")
        if (explicit) return true
        return duration in 1..180 && hasDimensions && width.toDouble() / height in 0.45..0.85
    }
}
