package com.inzyhere.universalvideoextractor

/** A recreated Shorts session restores its first selected item only. Swiping
 * inside the same session starts the next item normally; explicit seeks win. */
internal class ShortsResumeGate {
    private var initial = true
    fun initialPosition(explicitPositionMs: Long?, load: () -> Long?): Long? {
        if (!initial) return explicitPositionMs
        initial = false
        return explicitPositionMs ?: load()
    }
}
