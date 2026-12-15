package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class StaticPostEvidenceTest {
    @Test fun stableExposureIsBoundedAndNotRepeated() {
        val meter=StaticPostEvidence()
        val reports=(0L..30L).mapNotNull { meter.sample(it*1000,"post") }
        assertEquals(listOf(5L,10L,20L),reports)
    }
    @Test fun scrollingChangingItemAndLongGapsDoNotCount() {
        val meter=StaticPostEvidence()
        assertNull(meter.sample(0,"a"))
        assertNull(meter.sample(1000,"a"))
        assertNull(meter.sample(6000,"a"))
        assertNull(meter.sample(7000,null))
        assertNull(meter.sample(8000,"b"))
        assertNull(meter.sample(9000,"b"))
    }
}
