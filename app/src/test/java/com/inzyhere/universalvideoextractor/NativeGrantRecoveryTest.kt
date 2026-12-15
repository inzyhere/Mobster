package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class NativeGrantRecoveryTest {
    private fun exhausted() = NativeGrantRecovery().also {
        assertEquals(-1, it.nextQuality(-1))
        assertEquals(0, it.nextQuality(-1))
        assertNull(it.nextQuality(-1))
    }

    private fun advance(recovery: NativeGrantRecovery, start: Long, count: Int,
                        position: Long = start) {
        repeat(count) { i ->
            recovery.sample(start + i * 500L, position + i * 500L, true)
        }
    }

    @Test fun qualityAndFailureBudgetArePreserved() {
        val recovery = NativeGrantRecovery()
        assertEquals(480, recovery.nextQuality(480))
        assertEquals(0, recovery.nextQuality(480))
        assertNull(recovery.nextQuality(480))
        recovery.reset()
        assertEquals(0, recovery.nextQuality(720, decoderFailure = true))
    }

    @Test fun sustainedPlaybackRestoresBudget() {
        val recovery = exhausted()
        advance(recovery, 0, 30)
        assertEquals(2, recovery.attempts)
        recovery.sample(15_000, 15_000, true)
        assertEquals(0, recovery.attempts)
        assertEquals(-1, recovery.nextQuality(-1))
    }

    @Test fun pausesStallsSeeksAndMissingSamplesCannotRestoreBudget() {
        val pause = exhausted()
        advance(pause, 0, 21)
        pause.sample(10_500, 10_000, false)
        advance(pause, 11_000, 21, 10_000)
        assertEquals(2, pause.attempts)

        val stall = exhausted()
        repeat(121) { stall.sample(it * 500L, 100, true) }
        assertEquals(2, stall.attempts)

        val seek = exhausted()
        advance(seek, 0, 21)
        advance(seek, 10_500, 21, 60_000)
        assertEquals(2, seek.attempts)

        val gap = exhausted()
        advance(gap, 0, 21)
        advance(gap, 30_000, 21)
        assertEquals(2, gap.attempts)
    }

    @Test fun repeatedRecoveryEpisodesRemainBounded() {
        val recovery = NativeGrantRecovery()
        repeat(1_000) { episode ->
            assertEquals(-1, recovery.nextQuality(-1))
            assertEquals(0, recovery.nextQuality(-1))
            assertNull(recovery.nextQuality(-1))
            advance(recovery, episode * 20_000L, 31)
            assertEquals(0, recovery.attempts)
        }
    }
}
