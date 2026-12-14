package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class IndexedVideoRankingTest {
    data class Video(val title: String, val tier: Int = 10, val creator: String = "", val url: String = title)

    private fun rank(rows: List<Video>, signals: IndexedVideoRanking.Signals, query: String = "camera") =
        IndexedVideoRanking.rank(rows, query, signals, { it.tier }, { it.title }, { it.creator }, { it.url })

    @Test fun exactRelevanceAlwaysWins() {
        val exact = Video("camera guide", 20)
        val favorite = Video("camera cinema", 10)
        assertEquals(listOf(exact, favorite), rank(listOf(favorite, exact),
            IndexedVideoRanking.Signals(history = mapOf("liked_titles" to listOf("cinema")))))
    }

    @Test fun searchHistoryAndCreatorSignalsBreakTies() {
        val general = Video("camera guide")
        val favorite = Video("camera cinema", creator = "Studio One")
        assertEquals(listOf(favorite, general), rank(listOf(general, favorite),
            IndexedVideoRanking.Signals(history = mapOf("searched_queries" to listOf("cinema")),
                creators = mapOf("studio one" to 2.0))))
    }

    @Test fun disablingPersonalizationPreservesIndexOrderAndBlocks() {
        val a = Video("camera guide")
        val b = Video("camera cinema")
        val c = Video("camera other")
        assertEquals(listOf(a,b), rank(listOf(a,b,c), IndexedVideoRanking.Signals(
            history = mapOf("liked_titles" to listOf("cinema")), strength = 0.0, blocked = setOf(c.url))))
    }

    @Test fun repeatedQueryCannotAmplifyCurrentIntent() {
        val a = Video("camera guide")
        val b = Video("camera cinema")
        assertEquals(listOf(a,b), rank(listOf(a,b), IndexedVideoRanking.Signals(
            history = mapOf("searched_queries" to List(30) { "camera" }))))
    }

    @Test fun negativeHistoryReducesTieRank() {
        val a = Video("camera prank")
        val b = Video("camera tutorial")
        assertEquals(listOf(b,a), rank(listOf(a,b), IndexedVideoRanking.Signals(
            history = mapOf("disliked_titles" to listOf("prank")))))
    }
}
