package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

class MobsterRealtimeSequenceTest {
    @Test fun decimalCursorSupportsFullServerRange() {
        assertEquals(0L,realtimeSequence("0"))
        assertEquals(Long.MAX_VALUE,realtimeSequence("9223372036854775807"))
    }

    @Test fun malformedCursorNeverResumes() {
        for(raw in listOf("", "-1", "+1", "1.0", "١", " 1", "9223372036854775808")) {
            try {
                realtimeSequence(raw)
                fail("Invalid cursor accepted")
            } catch (_: IllegalArgumentException) {}
        }
    }
}
