package com.inzyhere.universalvideoextractor

/** Duration and displayed dimensions are authoritative when both are known. */
internal object MobsterMediaSurfacePolicy {
    fun measuredShort(durationMs: Long, width: Int, height: Int): Boolean? {
        if (durationMs > 180_000L) return false
        if (width in 1..16384 && height in 1..16384 && width >= height) return false
        if (durationMs <= 0L || width !in 1..16384 || height !in 1..16384) return null
        return height > width
    }

    /** Missing type metadata must select Watch, never prevent a playback attempt. */
    fun nativeShort(measured: Boolean?, knownShort: Boolean?, durationMs: Long): Boolean =
        durationMs <= 180_000L && (measured ?: (knownShort == true))

    fun shortCandidate(url: String, duration: Int, width: Int = 0, height: Int = 0): Boolean =
        ShortsEntrypointPolicy.routeShort(url, null, duration, false, false, false, width, height)
}

internal data class PlaybackVideoMetadata(val durationMs: Long, val width: Int, val height: Int) {
    val short: Boolean? get() = MobsterMediaSurfacePolicy.measuredShort(durationMs, width, height)
    val durationSeconds: Int get() = ((durationMs + 999) / 1000).coerceIn(0L, Int.MAX_VALUE.toLong()).toInt()

    companion object {
        fun fromEncodedDimensions(durationMs: Long, width: Int, height: Int, rotation: Int?): PlaybackVideoMetadata =
            if (rotation == 90 || rotation == 270) PlaybackVideoMetadata(durationMs, height, width)
            else PlaybackVideoMetadata(durationMs, width, height)
    }
}
