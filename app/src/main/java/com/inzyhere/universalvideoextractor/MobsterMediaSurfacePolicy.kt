package com.inzyhere.universalvideoextractor

/** Short-form eligibility does not depend on a video's aspect ratio. */
internal object MobsterMediaSurfacePolicy {
    @Suppress("UNUSED_PARAMETER")
    fun shortCandidate(url: String, duration: Int, width: Int = 0, height: Int = 0): Boolean {
        if (duration > 180 || duration < 0) return false
        val path = runCatching { java.net.URI(url).path.orEmpty().lowercase(java.util.Locale.ROOT) }.getOrDefault("")
        return duration in 1..180 || path.contains("/shorts/") || path.contains("/reel/")
    }
}
