package com.inzyhere.universalvideoextractor

/** Freshness controls revalidation; retention controls whether metadata is still
 * safe to display as an older snapshot. Neither grants media playback access. */
internal object MobsterFeedCacheAge {
    enum class State { FRESH, STALE, EXPIRED }
    const val FRESH_MS = 15L * 60 * 1000
    const val PUBLIC_RETENTION_MS = 7L * 24 * 60 * 60 * 1000
    const val NATIVE_MUSIC_RETENTION_MS = 24L * 60 * 60 * 1000
    const val LIVE_MS = 60_000L

    fun state(now: Long, writtenAt: Long, surface: String): State {
        if (writtenAt <= 0L || now < writtenAt) return State.EXPIRED
        val age = now - writtenAt
        val fresh = if (surface == "live") LIVE_MS else FRESH_MS
        val retention = when (surface) {
            "live" -> LIVE_MS
            "music" -> NATIVE_MUSIC_RETENTION_MS
            "home", "shorts", "discovery" -> PUBLIC_RETENTION_MS
            else -> return State.EXPIRED
        }
        return when {
            age <= fresh -> State.FRESH
            age <= retention -> State.STALE
            else -> State.EXPIRED
        }
    }
}
