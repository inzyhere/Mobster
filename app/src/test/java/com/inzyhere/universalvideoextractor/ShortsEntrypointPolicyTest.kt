package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class ShortsEntrypointPolicyTest {
    private val url = "https://example.org/video/known"
    @Test fun latestActualVideoObservationDeterminesShortHistoryRoute() {
        val rows = listOf(
            ShortsEntrypointPolicy.Observation(url, "watch_start", "shorts", 1),
            ShortsEntrypointPolicy.Observation(url, "impression", "home", 2),
            ShortsEntrypointPolicy.Observation("https://example.org/other", "watch_start", "home", 3),
            ShortsEntrypointPolicy.Observation(url, "watch_start", "music", 4, "audio")
        )
        assertTrue(ShortsEntrypointPolicy.observedShort(url, rows))
        assertFalse(ShortsEntrypointPolicy.observedShort(url, rows + ShortsEntrypointPolicy.Observation(url, "watch_start", "home", 5)))
        assertFalse(ShortsEntrypointPolicy.observedShort("https://example.org/unknown", rows))
    }

    @Test fun routerRejectsInvalidOrCredentialBearingUrls() {
        assertTrue(ShortsEntrypointPolicy.safeUrl(url))
        for (bad in listOf("file:///etc/passwd", "https://", "https://user:pass@example.org/video",
            "https://example.org:0/video", "https://example.org/video bad"))
            assertFalse(bad, ShortsEntrypointPolicy.safeUrl(bad))
    }
}
