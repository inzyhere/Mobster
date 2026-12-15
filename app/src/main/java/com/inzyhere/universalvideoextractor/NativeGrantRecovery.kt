package com.inzyhere.universalvideoextractor

/** Retry budget for one consecutive failure episode, not the lifetime of a video.
 * Samples come from the existing visible-player progress loop on the main thread.
 */
internal class NativeGrantRecovery {
    var attempts: Int = 0
        private set
    private var lastTimeMs: Long? = null
    private var lastPositionMs: Long = 0
    private var healthyMs: Long = 0

    fun nextQuality(currentQuality: Int, decoderFailure: Boolean = false): Int? {
        if (attempts >= 2) return null
        attempts++
        interrupt()
        return if (attempts == 1 && !decoderFailure) currentQuality else 0
    }

    fun sample(nowMs: Long, positionMs: Long, playing: Boolean) {
        if (attempts == 0 || !playing) {
            interrupt()
            return
        }
        val previous = lastTimeMs
        val elapsed = if (previous == null) 0 else nowMs - previous
        val advanced = positionMs - lastPositionMs
        // Ignore pause, stalls, seeks and missing progress-loop samples.
        healthyMs = if (elapsed in 1..1_500 && advanced > 0 && advanced <= elapsed * 4)
            healthyMs + elapsed else 0
        lastTimeMs = nowMs
        lastPositionMs = positionMs
        if (healthyMs >= 15_000) reset()
    }

    fun interrupt() {
        lastTimeMs = null
        healthyMs = 0
    }

    fun reset() {
        attempts = 0
        interrupt()
    }
}
