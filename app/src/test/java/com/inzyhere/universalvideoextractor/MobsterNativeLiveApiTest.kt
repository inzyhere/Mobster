package com.inzyhere.universalvideoextractor

import java.time.Instant
import org.junit.Assert.*
import org.junit.Test

class MobsterNativeLiveApiTest {
    @Test fun continuationRejectsHeaderInjectionAndUnboundedPages() {
        assertTrue(MobsterNativeLiveApi.opaque("a".repeat(43), 20, 256))
        assertFalse(MobsterNativeLiveApi.opaque("a".repeat(43) + "\r\n", 20, 256))
        assertFalse(MobsterNativeLiveApi.opaque("a".repeat(4097), 1, 4096))
    }

    @Test(expected = IllegalArgumentException::class)
    fun continuationStopsAtPageBudget() {
        MobsterNativeLiveApi.Continuation(null, "a".repeat(43), "abc", MobsterNativeLiveApi.MAX_PAGES)
    }

    @Test fun statusIsAnExpiringObservation() {
        val start = Instant.parse("2026-12-11T00:00:00Z")
        val end = start.plusSeconds(3600)
        val room = MobsterNativeLiveApi.Room("r", "c", "a", "title", "creator", "live", start, end, 1000L)
        assertEquals("Live at last check", room.status(61000L, start.plusSeconds(60)))
        assertEquals("Status needs refresh", room.status(61001L, start.plusSeconds(60)))
        assertEquals("Status needs refresh", room.status(999L, start))
        assertEquals("Schedule ended", room.status(1000L, end))
        val upcoming = room.copy(state = "upcoming")
        assertEquals("Upcoming", upcoming.status(1000L, start.minusSeconds(1)))
        assertEquals("Status needs refresh", upcoming.status(1000L, start))
    }
}
