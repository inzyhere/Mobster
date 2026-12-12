package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class MobsterLiveStudioApiTest {
    @Test fun localScheduleConvertsToUtc() {
        val now=Instant.parse("2026-12-11T10:00:00Z")
        val (start,end)=MobsterLiveStudioApi.scheduleTime("2026-12-11T16:00",60,ZoneId.of("Asia/Kolkata"),now)
        assertEquals("2026-12-11T10:30:00Z",start.toString())
        assertEquals("2026-12-11T11:30:00Z",end.toString())
    }
    @Test(expected=IllegalArgumentException::class)
    fun rejectsPastStart() {
        MobsterLiveStudioApi.scheduleTime("2026-12-11T10:00",60,ZoneId.of("UTC"),Instant.parse("2026-12-11T10:00:00Z"))
    }
    @Test(expected=IllegalArgumentException::class)
    fun rejectsAmbiguousDst() {
        MobsterLiveStudioApi.scheduleTime("2026-11-01T01:30",60,ZoneId.of("America/New_York"),Instant.parse("2026-10-31T00:00:00Z"))
    }
}
