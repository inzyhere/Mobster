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
    @Test fun pagerCompactionPreservesAbsoluteIndexAndUnseenTail() {
        val original=(0..699).toList()
        val count=retiredPagerPrefixCount(original.size,600,600,600,false,false)
        assertEquals(472,count)
        val retained=original.drop(count)
        assertEquals(600,retained[600-count])
        assertEquals(600,count+(600-count))
        assertEquals(original.drop(601),retained.drop(601-count))
    }
    @Test fun pagerCompactionWaitsForSettledAnchor() {
        assertEquals(0,retiredPagerPrefixCount(700,600,599,600,false,false))
        assertEquals(0,retiredPagerPrefixCount(700,600,600,601,false,false))
        assertEquals(0,retiredPagerPrefixCount(700,600,600,600,true,false))
        assertEquals(0,retiredPagerPrefixCount(700,700,700,700,false,true))
        assertEquals(0,retiredPagerPrefixCount(512,400,400,400,false,false))
    }
    @Test fun memoryPressureKeepsBackwardWindowAndNeverDropsUnseenRows() {
        assertEquals(68,retiredPagerPrefixCount(200,100,100,100,false,true))
        assertEquals(0,retiredPagerPrefixCount(200,100,100,100,false,false))
        assertEquals(0,retiredPagerPrefixCount(200,20,20,20,false,true))
        assertEquals(0,retiredPagerPrefixCount(128,100,100,100,false,true))
    }
    @Test fun repeatedPagerRetirementKeepsIndexAndIdentityHistoryBounded() {
        val ledger=RetiredFeedIdentities()
        var base=0
        var rows=(0 until 600).toList()
        repeat(200) {
            val anchor=rows.size-20
            val absolute=base+anchor
            val drop=retiredPagerPrefixCount(rows.size,anchor,anchor,anchor,false,false)
            rows.take(drop).forEach { ledger.retire(it.toString()) }
            base+=drop
            rows=rows.drop(drop)
            assertEquals(absolute,base+anchor-drop)
            assertEquals(absolute,rows[anchor-drop])
            val end=rows.last()+1
            rows=rows+(end until end+500)
        }
        assertEquals(4096,ledger.size)
        assertTrue((base-1).toString() in ledger)
        assertFalse("0" in ledger)
    }
}
