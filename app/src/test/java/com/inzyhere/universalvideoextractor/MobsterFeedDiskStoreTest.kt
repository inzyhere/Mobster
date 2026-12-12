package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterFeedDiskStoreTest {
    @Test fun scopeIsSeparatedAndUnambiguous() {
        assertNotEquals(MobsterFeedDiskStore.scope("a", null), MobsterFeedDiskStore.scope(null, "a"))
        assertNotEquals(MobsterFeedDiskStore.scope("a|b", "c"), MobsterFeedDiskStore.scope("a", "b|c"))
    }

    @Test fun expiryAndClockRollback() {
        assertTrue(MobsterFeedDiskStore.fresh(61_000L, 1_000L, "live"))
        assertFalse(MobsterFeedDiskStore.fresh(61_001L, 1_000L, "live"))
        assertFalse(MobsterFeedDiskStore.fresh(999L, 1_000L, "home"))
        assertFalse(MobsterFeedDiskStore.fresh(901_001L, 1_000L, "music"))
    }

    @Test fun windowRetainsAnchorAndBoundsRows() {
        val rows = (0..199).map { MobsterFeedDiskStore.Row("$it", "t", "c", "p") }
        val slice = MobsterFeedDiskStore.window(rows, "100")
        assertEquals(64, slice.size)
        assertEquals("100", slice[16].key)
        assertTrue(MobsterFeedDiskStore.window(rows, "199").any { it.key == "199" })
    }

    @Test fun signedOrUnknownVideoUrlsAreExcluded() {
        val row = MobsterFeedDiskStore.Row("https://www.youtube.com/watch?v=abcdefghijk", "t", "c", "YouTube",
            "https://i.ytimg.com/a?secret=x")
        assertEquals("", MobsterFeedDiskStore.sanitize("home", row)?.artwork)
        assertNull(MobsterFeedDiskStore.sanitize("home", row.copy(key = "https://cdn.example.org/a.mp4?token=x")))
        assertNull(MobsterFeedDiskStore.sanitize("music", row))
    }
}
