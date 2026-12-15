package com.inzyhere.universalvideoextractor

import java.io.File
import java.nio.file.Files
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.*
import org.junit.Test

class LegacyPlaybackCacheCleanupTest {
    private fun withDirectory(block: (File) -> Unit) {
        val root = Files.createTempDirectory("legacy-playback-cache").toFile()
        try { block(root) } finally { root.deleteRecursively() }
    }

    private fun seed(root: File, name: String) = File(root, name).apply {
        mkdirs()
        File(this, "sample").writeText("bytes")
    }

    @Test fun deferredRetirementOnlyDeletesOldStreamingDirectories() = withDirectory { root ->
        val old = listOf(seed(root, "mobster_media"), seed(root, "mobster_audio"))
        val retained = listOf(seed(root, "downloads"), seed(root, "other-cache"),
            seed(root, LegacyPlaybackCacheCleanup.VIDEO_DIRECTORY),
            seed(root, LegacyPlaybackCacheCleanup.AUDIO_DIRECTORY))
        val cleanup = LegacyPlaybackCacheCleanup()
        lateinit var job: Runnable
        cleanup.start(root, { job = it }, { assertTrue(it.deleteRecursively()) })
        assertFalse(cleanup.complete)
        assertTrue(old.all { it.exists() })
        job.run()
        assertTrue(cleanup.complete)
        assertTrue(old.none { it.exists() })
        assertTrue(retained.all { File(it, "sample").readText() == "bytes" })
    }

    @Test fun failedDeletionBlocksCachingUntilNextProcessRetry() = withDirectory { root ->
        val video = seed(root, "mobster_media")
        val audio = seed(root, "mobster_audio")
        val cleanup = LegacyPlaybackCacheCleanup()
        cleanup.start(root, { it.run() }) {
            if (it == video) throw java.io.IOException("fixture")
            assertTrue(it.deleteRecursively())
        }
        assertFalse(cleanup.complete)
        assertTrue(video.exists())
        assertFalse(audio.exists())
        cleanup.start(root, { fail("duplicate schedule") }, { fail("duplicate delete") })
        val nextProcess = LegacyPlaybackCacheCleanup()
        nextProcess.start(root, { it.run() }, { assertTrue(it.deleteRecursively()) })
        assertTrue(nextProcess.complete)
        assertFalse(video.exists())
    }

    @Test fun silentDeletionAndSchedulerFailureDoNotEnableCache() = withDirectory { root ->
        seed(root, "mobster_media")
        val silent = LegacyPlaybackCacheCleanup()
        silent.start(root, { it.run() }, {})
        assertFalse(silent.complete)
        val rejected = LegacyPlaybackCacheCleanup()
        rejected.start(root, { throw IllegalStateException("fixture") }, {})
        assertFalse(rejected.complete)
    }

    @Test fun cleanInstallAndConcurrentStartsScheduleOnce() = withDirectory { root ->
        val cleanup = LegacyPlaybackCacheCleanup()
        val scheduled = AtomicInteger()
        val pool = Executors.newFixedThreadPool(8)
        try {
            (1..1000).map {
                pool.submit {
                    cleanup.start(root, { scheduled.incrementAndGet(); it.run() },
                        { error("no legacy cache") })
                }
            }.forEach { it.get() }
        } finally { pool.shutdown() }
        assertEquals(1, scheduled.get())
        assertTrue(cleanup.complete)
    }
}
