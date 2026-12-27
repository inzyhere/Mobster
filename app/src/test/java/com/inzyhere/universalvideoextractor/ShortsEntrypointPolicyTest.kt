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
    @Test fun authoritativeClassificationWinsOverDurationAndHistory() {
        assertTrue(ShortsEntrypointPolicy.routeShort(url,true,0,false,false,false))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,false,43,true,false,false))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,null,43,false,false,false))
        assertTrue(ShortsEntrypointPolicy.routeShort(url,null,43,false,false,false,1080,1920))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,true,43,true,false,false,1920,1080))
        assertTrue(ShortsEntrypointPolicy.routeShort(url,false,43,false,false,false,1080,1920))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,null,181,true,false,false))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,true,43,true,true,false))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,true,43,true,false,true))
    }

    @Test fun canonicalAndObservedShortsNeverDependOnEntryScreen() {
        assertTrue(ShortsEntrypointPolicy.routeShort("https://www.youtube.com/shorts/AbCdEfGhI12",null,0,false,false,false))
        assertTrue(ShortsEntrypointPolicy.routeShort(url,null,0,true,false,false))
        assertFalse(ShortsEntrypointPolicy.routeShort(url,null,0,false,false,false))
        assertFalse(ShortsEntrypointPolicy.canonicalShort("https://youtube.com.example.org/shorts/AbCdEfGhI12"))
        assertTrue(ShortsEntrypointPolicy.localUri("content://media/external/video/media/43"))
        assertFalse(ShortsEntrypointPolicy.localUri("https://example.org/a"))
    }
}
