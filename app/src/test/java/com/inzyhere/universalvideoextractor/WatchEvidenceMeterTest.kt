package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class WatchEvidenceMeterTest {
    @Test fun resumeAndSeekDoNotBecomeWatchTime() {
        val m=WatchEvidenceMeter()
        m.sample(0,90000,true)
        m.sample(1000,91000,true)
        m.discontinuity()
        m.sample(2000,99000,true)
        m.sample(3000,100000,true)
        assertEquals(2L,m.takeReport(true))
        assertFalse(m.takeCompletion(100000))
    }
    @Test fun bufferingAndLongGapsDoNotCount() {
        val m=WatchEvidenceMeter()
        m.sample(0,0,true)
        m.sample(1000,1000,true)
        m.sample(2000,1000,false)
        m.sample(3000,1000,true)
        m.sample(9000,7000,true)
        assertEquals(1L,m.takeReport(true))
    }
    @Test fun repeatedIntervalsDoNotFakeCompletion() {
        val m=WatchEvidenceMeter()
        repeat(3) { cycle ->
            m.discontinuity()
            for(i in 0..5) m.sample(cycle*10000L+i*1000L,i*1000L,true)
        }
        assertEquals(15L,m.takeReport())
        assertFalse(m.takeCompletion(20000))
    }
    @Test fun completionRequiresCoverageAndIsReportedOnce() {
        val m=WatchEvidenceMeter()
        for(i in 0..10) m.sample(i*1000L,i*1000L,true)
        assertTrue(m.takeCompletion(10000))
        assertFalse(m.takeCompletion(10000))
        assertEquals(10L,m.takeReport())
        assertNull(m.takeReport(true))
    }
    @Test fun fastPlaybackCountsElapsedRatherThanPlayhead() {
        val m=WatchEvidenceMeter()
        for(i in 0..5) m.sample(i*1000L,i*2000L,true,2f)
        assertEquals(5L,m.takeReport())
        assertTrue(m.takeCompletion(10000))
    }
}
