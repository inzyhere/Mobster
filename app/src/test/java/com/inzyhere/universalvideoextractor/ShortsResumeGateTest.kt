package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ShortsResumeGateTest {
    @Test fun restoredShortResumesOnlyOnFirstActivation() {
        val gate = ShortsResumeGate()
        var reads = 0
        assertEquals(12_340L,gate.initialPosition(null) { reads++; 12_340L } ?: -1L)
        assertNull(gate.initialPosition(null) { reads++; 91L })
        assertEquals(1,reads)
        assertEquals(3L,gate.initialPosition(3L) { error("must not load") } ?: -1L)
    }

    @Test fun explicitSeekWinsEvenOnInitialSelection() {
        val gate = ShortsResumeGate()
        assertEquals(0L,gate.initialPosition(0L) { error("must not load") } ?: -1L)
        assertNull(gate.initialPosition(null) { error("must not load") })
    }
}
