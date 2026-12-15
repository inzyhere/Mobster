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
    @Test fun indexedVideoSearchPrefetchesEightRowsBeforeEnd() {
        assertFalse(MobsterFeedLookahead.needsPage(20, 10, MobsterFeedLookahead.VIDEO_SEARCH))
        assertTrue(MobsterFeedLookahead.needsPage(20, 11, MobsterFeedLookahead.VIDEO_SEARCH))
        assertFalse(MobsterFeedLookahead.needsPage(1, -1, MobsterFeedLookahead.VIDEO_SEARCH))
        assertTrue(MobsterFeedLookahead.needsPage(1, 0, MobsterFeedLookahead.VIDEO_SEARCH))
    }

    @Test fun indexedSearchBoundsEmptyWindowsAndResetsOnUniqueResults() {
        var empty = 0
        repeat(5) { empty = MobsterFeedLookahead.nextEmptySearchPages(empty, 0) }
        assertEquals(MobsterFeedLookahead.MAX_EMPTY_SEARCH_PAGES, empty)
        assertEquals(0, MobsterFeedLookahead.nextEmptySearchPages(empty, 1))
        assertEquals(1, MobsterFeedLookahead.nextEmptySearchPages(0, 0))
    }
}
