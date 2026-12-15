package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MixedHomeRankingTest {
    @Test fun newImageAndLiveCompeteWithUnseenVideo() {
        val (prefix,tail)=planMixedHomeRanking(listOf("seen","visible","unseen-video"),
            setOf("visible"),listOf("seen","visible","unseen-video","image","live"))
        assertEquals(listOf("seen","visible"),prefix)
        assertEquals(listOf("unseen-video","image","live"),tail)
    }
    @Test fun removedRowsCannotSurviveAndDuplicatesAreEliminated() {
        val (prefix,tail)=planMixedHomeRanking(listOf("removed","a","a","b"),setOf("a"),
            listOf("a","b","b","c"))
        assertEquals(listOf("a"),prefix)
        assertEquals(listOf("b","c"),tail)
    }
    @Test fun initialPageUsesOneCandidatePool() {
        val (prefix,tail)=planMixedHomeRanking(emptyList(),emptySet(),listOf("video","audio","image"))
        assertTrue(prefix.isEmpty())
        assertEquals(listOf("video","audio","image"),tail)
    }
}
