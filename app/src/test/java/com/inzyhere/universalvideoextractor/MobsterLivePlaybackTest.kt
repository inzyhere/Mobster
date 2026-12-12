package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import java.time.Instant

class MobsterLivePlaybackTest {
    private val base = "https://edge.example.org"
    private val room = "11111111-1111-4111-8111-111111111111"
    private val prefix = "$base/hls/$room/"
    @Test fun onlyFixedHttpsRoomResources() {
        assertTrue(MobsterLivePlayback.allowedResource(base,room,prefix+"index.m3u8"))
        assertTrue(MobsterLivePlayback.allowedResource(base,room,prefix+"seg-1.mp4"))
        for (url in listOf(prefix+"index.m3u8?grant=x",prefix+"../a.mp4",
            prefix+"x%2Fy.mp4",prefix+"x.mp4#fragment", "http://edge.example.org/hls/$room/a.mp4",
            "https://other.example.org/hls/$room/a.mp4", "https://edge.example.org:444/hls/$room/a.mp4"))
            assertFalse(url,MobsterLivePlayback.allowedResource(base,room,url))
    }
    @Test fun expirationUsesBothClocksAndDoesNotExposeToken() {
        val expiry = Instant.parse("2026-12-11T00:00:00Z")
        val grant = MobsterLivePlayback.Grant("a".repeat(43),expiry,1000L)
        assertTrue(grant.valid(999L,expiry.minusSeconds(1)))
        assertFalse(grant.valid(1000L,expiry.minusSeconds(1)))
        assertFalse(grant.valid(999L,expiry))
        assertFalse(grant.toString().contains("a".repeat(43)))
    }
}
