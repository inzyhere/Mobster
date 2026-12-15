package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class PlaybackSourceRetentionTest {
    @Test fun unresolvedCenterStillHasHardLimit() {
        val ranks = (0..19).associate { "s$it" to it }
        assertEquals((0..13).map { "s$it" }.toSet(),
            playbackSourceEvictions(ranks, null, null, 2))
    }

    @Test fun attachedSourceOutsideWindowIsProtected() {
        val ranks = linkedMapOf("active" to -100, "a" to 8, "b" to 9,
            "c" to 10, "d" to 11, "e" to 12, "far" to 13)
        assertEquals(setOf("far"), playbackSourceEvictions(ranks, "active", 10, 2))
    }

    @Test fun repeatedRankCannotAccumulateSources() {
        val ranks = (0..30).associate { "s$it" to 4 }
        assertEquals(setOf("s0", "s26", "s27", "s28", "s29", "s30"),
            ranks.keys - playbackSourceEvictions(ranks, "s0", 4, 2))
    }

    @Test fun rankDistanceDoesNotOverflow() {
        assertEquals(setOf("far"), playbackSourceEvictions(
            mapOf("far" to Int.MIN_VALUE, "near" to Int.MAX_VALUE), null, Int.MAX_VALUE, 2))
    }

    @Test fun repeatedHandoffsStayBounded() {
        val ranks = linkedMapOf<String, Int>()
        repeat(10_000) { i ->
            val active = "active$i"
            ranks[active] = i
            repeat(8) { j -> ranks["candidate${i}_$j"] = i + j % 3 }
            playbackSourceEvictions(ranks, active, i, 2).forEach(ranks::remove)
            assertTrue(ranks.size <= 6)
            assertTrue(active in ranks)
        }
    }
}
