package com.inzyhere.universalvideoextractor

import java.io.File
import java.util.concurrent.atomic.AtomicBoolean

/** Only the two obsolete streaming caches. Never enumerate or clear app storage. */
internal class LegacyPlaybackCacheCleanup {
    private val started = AtomicBoolean(false)
    @Volatile var complete: Boolean = false
        private set

    fun start(cacheDir: File, schedule: (Runnable) -> Unit, deleteCache: (File) -> Unit) {
        if (!started.compareAndSet(false, true)) return
        try {
            schedule(Runnable {
                var removed = true
                for (name in listOf("mobster_media", "mobster_audio")) {
                    val dir = File(cacheDir, name)
                    try {
                        if (dir.exists()) deleteCache(dir)
                        if (dir.exists()) removed = false
                    } catch (_: Exception) {
                        removed = false
                    }
                }
                complete = removed
            })
        } catch (_: Exception) {
            // Network-only fallback remains available; retry next process launch.
            complete = false
        }
    }

    companion object {
        const val VIDEO_DIRECTORY = "mobster_media_public_v2"
        const val AUDIO_DIRECTORY = "mobster_audio_public_v2"
    }
}
