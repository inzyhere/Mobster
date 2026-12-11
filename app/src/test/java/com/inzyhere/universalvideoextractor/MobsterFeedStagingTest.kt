package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterFeedStagingTest {
    @Test fun stagingOnlyKeepsUnseenUniqueBoundedRows() {
        val rows = MobsterFeedStaging.unseen(listOf("a", "b", "b") + (0..30).map { it.toString() },
            listOf("a")) { it }
        assertEquals(12, rows.size)
        assertEquals("b", rows.first())
        assertEquals(rows.size, rows.distinct().size)
        assertFalse("a" in rows)
    }

    @Test fun freshnessIsBoundedAndLiveIsShorter() {
        assertTrue(MobsterFeedStaging.fresh(61_000L, 1_000L, true))
        assertFalse(MobsterFeedStaging.fresh(61_001L, 1_000L, true))
        assertTrue(MobsterFeedStaging.fresh(121_000L, 1_000L, false))
        assertFalse(MobsterFeedStaging.fresh(121_001L, 1_000L, false))
        assertFalse(MobsterFeedStaging.fresh(999L, 1_000L, false))
    }
}
