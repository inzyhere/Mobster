package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class MobsterImmersiveLiveViewerTest {
    private val now = Instant.parse("2026-12-15T00:00:00Z")
    private fun room(id: String, state: String = "live", access: Boolean = true,
                     end: Instant = now.plusSeconds(120), observed: Long = 1) =
        MobsterNativeLiveApi.Room(id,"content","creator",id,"Creator",state,
            now.minusSeconds(10),end,observed,access)

    @Test fun adjacentMetadataIncludesOnlyEligibleLiveRooms() {
        val initial = room("initial")
        val result = mergeLiveViewerRooms(listOf(initial),listOf(
            room("initial",observed=2),room("next"),room("next"),
            room("scheduled",state="upcoming"),room("denied",access=false),
            room("expired",end=now)),now)
        assertEquals(listOf("initial","next"),result.map { it.roomId })
        assertEquals(2L,result.first().observedAt)
    }

    @Test fun appendingPagesDoesNotReorderActiveRoom() {
        val current=listOf(room("a"),room("b"))
        val result=mergeLiveViewerRooms(current,listOf(room("b",observed=3),room("c"),room("a")),now)
        assertEquals(listOf("a","b","c"),result.map { it.roomId })
        assertEquals(3L,result[1].observedAt)
    }
}
