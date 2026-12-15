package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class AdaptiveFeedOrderTest {
    @Test fun preservesSeenAndPreloadedRows() {
        val current=listOf("a","b","c","d","e","f")
        val prefix=protectedFeedPrefix(current,setOf("a","b"),1)
        assertEquals(listOf("a","b","c"),prefix)
        assertEquals(listOf("a","b","c","e","d","f"),
            applyAdaptiveFeedOrder(current,prefix,listOf("d","e"),listOf("e","d")))
    }
    @Test fun scrollDuringRankingCannotMoveNewlyExposedRow() {
        val current=listOf("a","b","c","d","e")
        val prefix=protectedFeedPrefix(current,setOf("a","c"))
        assertEquals(listOf("a","b","c","e","d"),
            applyAdaptiveFeedOrder(current,prefix,listOf("b","c","d","e"),listOf("e","c","b","d")))
    }
    @Test fun blockedTailStaysRemovedAndUnknownKeysIgnored() {
        assertEquals(listOf("a","c","d"),applyAdaptiveFeedOrder(listOf("a","b","c","d"),
            listOf("a"),listOf("b","c"),listOf("unknown","c","c")))
    }
}
