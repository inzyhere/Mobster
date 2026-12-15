package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class FeedRetentionTest {
    @Test fun oldRowsRetiredOnlyBehindCurrentViewport() {
        val rows=(0..1000).map { it.toString() }
        assertEquals((0..471).map { it.toString() },
            retiredHomePrefix(rows,setOf("600","601")))
        assertTrue(retiredHomePrefix(rows,setOf("100")).isEmpty())
        assertTrue(retiredHomePrefix(rows,setOf("unknown")).isEmpty())
        assertTrue(retiredHomePrefix(rows.take(500),setOf("400")).isEmpty())
    }
    @Test fun exactHistoryIsBounded() {
        val ledger=RetiredFeedIdentities(3)
        listOf("a","b","c","a","d").forEach(ledger::retire)
        assertEquals(3,ledger.size)
        assertFalse("b" in ledger)
        assertTrue("a" in ledger)
        assertFalse("A" in ledger)
    }
    @Test fun recentPagesBoundedAndInvalidTimesRejected() {
        val entries=(1L..12L).associate { "page$it" to 1000L+it }+
            mapOf("old" to 1L,"future" to 2000L,"missing" to 0L)
        val keep=retainedPageCacheKeys(entries,1012L,limit=8,ttl=100L)
        assertEquals((5..12).map { "page$it" }.toSet(),keep)
    }
}
