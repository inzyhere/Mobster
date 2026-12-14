package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class NativePlayerSeekTest {
    @Test fun doubleTapSeekClampsToMediaBounds() {
        assertEquals(0L, mobsterSeekTarget(2_000L, 60_000L, -10_000L))
        assertEquals(60_000L, mobsterSeekTarget(55_000L, 60_000L, 10_000L))
        assertEquals(30_000L, mobsterSeekTarget(20_000L, 60_000L, 10_000L))
    }

    @Test fun unknownDurationDoesNotForceSeekToZero() {
        assertEquals(15_000L, mobsterSeekTarget(5_000L, -1L, 10_000L))
        assertEquals(Long.MAX_VALUE, mobsterSeekTarget(Long.MAX_VALUE - 10L, -1L, 20L))
    }

    @Test fun scrubFractionHandlesBoundsAndInvalidInput() {
        assertEquals(0L, mobsterSeekFraction(-0.5f, 60_000L))
        assertEquals(60_000L, mobsterSeekFraction(1.5f, 60_000L))
        assertEquals(30_000L, mobsterSeekFraction(.5f, 60_000L))
        assertEquals(0L, mobsterSeekFraction(Float.NaN, 60_000L))
        assertEquals(0L, mobsterSeekFraction(.5f, 0L))
    }
}
