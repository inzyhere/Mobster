package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMusicSearchLookaheadTest {
    @Test fun prefetchesBeforeNativeBoundaryRatherThanMixedListEnd() {
        assertFalse(MobsterFeedLookahead.needsSectionPage(30, 0, 5, 10))
        assertTrue(MobsterFeedLookahead.needsSectionPage(30, 15, 19, 10))
        assertTrue(MobsterFeedLookahead.needsSectionPage(30, 28, 34, 10))
        assertFalse(MobsterFeedLookahead.needsSectionPage(30, 31, 38, 10))
    }

    @Test fun emptyNativePageCanContinueOnlyWithMeasuredSentinel() {
        assertFalse(MobsterFeedLookahead.needsSectionPage(0, -1, -1, 10))
        assertTrue(MobsterFeedLookahead.needsSectionPage(0, 0, 4, 10))
        assertFalse(MobsterFeedLookahead.needsSectionPage(0, 1, 4, 10))
    }
}
