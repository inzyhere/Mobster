package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class MobsterFeedCacheAgeTest {
    private val written = 10_000L
    private fun state(offset: Long, surface: String) = MobsterFeedCacheAge.state(written + offset, written, surface)

    @Test fun cachedPublicContentSurvivesFreshnessExpiryButNotRetention() {
        for (surface in listOf("home", "shorts", "discovery")) {
            assertEquals(MobsterFeedCacheAge.State.FRESH, state(MobsterFeedCacheAge.FRESH_MS, surface))
            assertEquals(MobsterFeedCacheAge.State.STALE, state(MobsterFeedCacheAge.FRESH_MS + 1, surface))
            assertEquals(MobsterFeedCacheAge.State.STALE, state(MobsterFeedCacheAge.PUBLIC_RETENTION_MS, surface))
            assertEquals(MobsterFeedCacheAge.State.EXPIRED, state(MobsterFeedCacheAge.PUBLIC_RETENTION_MS + 1, surface))
        }
    }

    @Test fun ephemeralLiveIsNeverPresentedAsStale() {
        assertEquals(MobsterFeedCacheAge.State.FRESH, state(MobsterFeedCacheAge.LIVE_MS, "live"))
        assertEquals(MobsterFeedCacheAge.State.EXPIRED, state(MobsterFeedCacheAge.LIVE_MS + 1, "live"))
    }

    @Test fun scopedMusicMetadataUsesShorterHardRetention() {
        assertEquals(MobsterFeedCacheAge.State.STALE, state(MobsterFeedCacheAge.FRESH_MS + 1, "music"))
        assertEquals(MobsterFeedCacheAge.State.EXPIRED, state(MobsterFeedCacheAge.NATIVE_MUSIC_RETENTION_MS + 1, "music"))
    }

    @Test fun invalidTimeAndUnknownSurfaceFailClosed() {
        assertEquals(MobsterFeedCacheAge.State.EXPIRED, state(-1, "home"))
        assertEquals(MobsterFeedCacheAge.State.EXPIRED, state(0, " private"))
        assertEquals(MobsterFeedCacheAge.State.EXPIRED, MobsterFeedCacheAge.state(written, 0, "home"))
    }
}
