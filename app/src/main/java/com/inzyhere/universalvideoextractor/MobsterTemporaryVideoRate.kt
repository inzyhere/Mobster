package com.inzyhere.universalvideoextractor

/** A press-scoped rate change; the selected speed belongs to the user, not the gesture. */
internal class MobsterTemporaryVideoRate(
    private val read: () -> Float,
    private val write: (Float) -> Unit,
    private val boost: Float = 2f
) {
    private var previous: Float? = null

    fun start() {
        if (previous != null) return
        previous = read()
        write(boost)
    }

    fun finish() {
        val original = previous ?: return
        previous = null
        // A separately changed speed must not be overwritten by a completed press.
        if (read() == boost) write(original)
    }
}
