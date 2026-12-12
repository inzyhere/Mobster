package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterFeedIdentityTest {
    @Test fun youtubeFormsMergeWithoutCollidingWithOtherProviders() {
        val rows = listOf("https://youtu.be/abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijk&feature=share",
            "https://www.youtube.com/shorts/abcdefghijk", "https://example.org/abcdefghijk")
        assertEquals(2, MobsterFeedIdentity.merge(emptyList(), rows, MobsterFeedIdentity::key).size)
    }
    @Test fun unknownSourceQueryAndCaseArePreserved() {
        val rows = listOf("https://example.org/watch?v=A", "https://example.org/watch?v=B",
            "https://example.org/A", "https://example.org/a")
        assertEquals(4, MobsterFeedIdentity.merge(emptyList(), rows, MobsterFeedIdentity::key).size)
    }
    @Test fun noGrowthStopsAfterThreeAndResetsOnNewRows() {
        assertEquals(3, MobsterFeedIdentity.noGrowth(4,4,2))
        assertEquals(0, MobsterFeedIdentity.noGrowth(4,5,3))
        assertEquals(3, MobsterFeedIdentity.noGrowth(4,4,3))
    }
}
