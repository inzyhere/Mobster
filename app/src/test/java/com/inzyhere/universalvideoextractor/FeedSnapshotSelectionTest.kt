package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class FeedSnapshotSelectionTest {
    @Test fun selectsBoundedWindowWithoutCopyingEntireFeed() {
        var visits=0
        val rows=(0 until 100000).toList()
        val saved=selectFeedSnapshot(rows,50000,64) { visits++; it }
        assertEquals(64,saved.rows.size)
        assertEquals(50000,saved.anchor)
        assertEquals((49984 until 50048).toList(),saved.rows)
        assertEquals(64,visits)
    }
    @Test fun transientAnchorRestoresNearestEligibleRow() {
        val saved=selectFeedSnapshot(listOf("a","live","image","b","c"),1,4) {
            it.takeUnless { key -> key=="live" || key=="image" }
        }
        assertEquals(listOf("a","b","c"),saved.rows)
        assertEquals("b",saved.anchor)
    }
    @Test fun backfillsNearEndAndHandlesEmptySources() {
        val saved=selectFeedSnapshot((0..9).toList(),9,4) { it }
        assertEquals(listOf(6,7,8,9),saved.rows)
        assertEquals(9,saved.anchor)
        assertTrue(selectFeedSnapshot(emptyList<Int>(),0,4) { it }.rows.isEmpty())
    }
    @Test fun nativeWarmWindowPreservesVisibleRowsAndOnlyResumesAtRetainedTail() {
        val rows=(0 until 600).toList()
        val late=selectWarmFeedWindow(rows,550,200)
        assertEquals((400 until 600).toList(),late.rows)
        assertTrue(late.includesTail)
        val early=selectWarmFeedWindow(rows,70,200)
        assertTrue(70 in early.rows)
        assertEquals(200,early.rows.size)
        assertFalse(early.includesTail)
        val unknown=selectWarmFeedWindow(rows,null,200)
        assertEquals(late,unknown)
        assertTrue(selectWarmFeedWindow(emptyList<Int>(),null,200).includesTail)
        assertEquals(rows.take(6),selectWarmFeedWindow(rows.take(6),0,200).rows)
    }
}
