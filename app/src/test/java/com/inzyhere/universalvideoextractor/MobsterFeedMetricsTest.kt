package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterFeedMetricsTest {
    @Test fun rollingPercentilesAndCumulativeCounters() {
        val window = MetricWindow()
        var result = window.add(1)
        for (i in 2..144) result = window.add(i.toLong())
        assertEquals(144L, result.count)
        assertEquals(10440L, result.sum)
        assertEquals(128, result.windowSize)
        assertEquals(80L, result.p50)
        assertEquals(138L, result.p95)
    }

    @Test fun sumSaturatesAndNegativeSamplesClamp() {
        val window = MetricWindow()
        assertEquals(0L, window.add(-1).sum)
        window.add(Long.MAX_VALUE)
        assertEquals(Long.MAX_VALUE, window.add(1).sum)
    }
}
