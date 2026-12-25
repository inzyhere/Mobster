package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterGuestSearchHistoryTest {
    @Test fun guestHistoryPersistsNormalizesAndCanBeCleared() {
        val context = RuntimeEnvironment.getApplication()
        MobsterGuestSearchHistory.clear(context)
        val now = System.currentTimeMillis()
        MobsterGuestSearchHistory.record(context, "Film   Noir", "videos", now)
        MobsterGuestSearchHistory.record(context, "film noir", "videos", now)
        assertEquals(listOf("film noir"), MobsterGuestSearchHistory.entries(context).map { it.query })
        assertTrue(MobsterGuestSearchHistory.rankingEvents(context).all { !it.has("account_id") })
        MobsterGuestSearchHistory.remove(context, "FILM NOIR")
        assertTrue(MobsterGuestSearchHistory.entries(context).isEmpty())
        MobsterGuestSearchHistory.clear(context)
    }

    @Test fun boundedHistoryExpiresAndRejectsInvalidInput() {
        val now = System.currentTimeMillis()
        var entries = listOf(MobsterGuestSearchHistory.Entry("expired", "web", now - 91L * 24 * 60 * 60 * 1000))
        repeat(35) { entries = MobsterGuestSearchHistory.update(entries, "query $it", "web", now + it) }
        assertEquals(30, entries.size)
        assertEquals("query 34", entries.first().query)
        assertFalse(entries.any { it.query == "expired" })
        assertEquals(entries, MobsterGuestSearchHistory.update(entries, "a\nb", "web", now + 36))
        assertNull(MobsterGuestSearchHistory.normalize(" "))
    }
}
