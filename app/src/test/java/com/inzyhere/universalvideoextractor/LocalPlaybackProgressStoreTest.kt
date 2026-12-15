package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LocalPlaybackProgressStoreTest {
    private fun episode(season: Int, number: Int) = CatalogContentContext(
        addonManifestUrl = "https://v3-cinemeta.strem.io/manifest.json",
        metaId = "series:example",
        streamVideoId = "series:example:$season:$number",
        contentType = "series",
        season = season,
        episode = number
    )

    @Test
    fun catalogueEpisodeKeyIsStableAcrossPageUrlChanges() {
        val context = episode(1, 1)
        assertTrue(context.isValid())
        assertEquals(
            LocalPlaybackProgressStore.key("https://example.invalid/a", context),
            LocalPlaybackProgressStore.key("https://example.invalid/b", context)
        )
    }

    @Test
    fun differentEpisodesHaveDifferentProgressKeys() {
        assertNotEquals(
            LocalPlaybackProgressStore.key("", episode(1, 1)),
            LocalPlaybackProgressStore.key("", episode(1, 2))
        )
        assertNotEquals(
            LocalPlaybackProgressStore.key("", episode(1, 1)),
            LocalPlaybackProgressStore.key("", episode(2, 1))
        )
    }

    @Test
    fun resumeRejectsCompletedZeroAndEndOfMediaCheckpoints() {
        fun resume(position: Long, duration: Long, completed: Boolean = false) =
            LocalPlaybackProgressStore.Progress(position, duration, 0L, completed).resumePositionMs()
        assertEquals(1200L, resume(1200L, 9000L))
        assertEquals(1200L, resume(1200L, 0L))
        assertEquals(null, resume(1200L, 9000L, true))
        assertEquals(null, resume(0L, 9000L))
        assertEquals(null, resume(-1L, 9000L))
        assertEquals(null, resume(9000L, 9000L))
        assertEquals(null, resume(10000L, 9000L))
    }

    @Test
    fun ordinaryMediaUsesItsPageUrlAsIdentity() {
        assertEquals(
            LocalPlaybackProgressStore.key("https://media.example/video.mp4", null),
            LocalPlaybackProgressStore.key("https://media.example/video.mp4", null)
        )
        assertNotEquals(
            LocalPlaybackProgressStore.key("https://media.example/a.mp4", null),
            LocalPlaybackProgressStore.key("https://media.example/b.mp4", null)
        )
    }
}
