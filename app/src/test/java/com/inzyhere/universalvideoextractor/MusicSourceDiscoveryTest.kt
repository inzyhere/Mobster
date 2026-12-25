package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MusicSourceDiscoveryTest {
    @Test fun officialSearchKeepsQueryAsData() {
        assertEquals("https://music.youtube.com/search?q=rock+%26+roll",
            MusicSourceDiscovery.youtubeMusicSearchUrl(" rock & roll "))
        assertEquals("https://music.youtube.com/search?q=%E0%A4%97%E0%A4%BE%E0%A4%A8%E0%A4%BE",
            MusicSourceDiscovery.youtubeMusicSearchUrl("गाना"))
        assertNull(MusicSourceDiscovery.youtubeMusicSearchUrl(" "))
        assertNull(MusicSourceDiscovery.youtubeMusicSearchUrl("a"))
        assertNull(MusicSourceDiscovery.youtubeMusicSearchUrl("a".repeat(101)))
        assertNull(MusicSourceDiscovery.youtubeMusicSearchUrl("a\nb"))
    }

    @Test fun quickPicksRetainSourceOrderAndDeduplicate() {
        assertEquals(listOf("n1", "e1", "n2", "e2"),
            MusicSourceDiscovery.quickPicks(listOf("n1", "n2", "n3"), listOf("e1", "e2"), 4) { it })
        assertEquals(listOf("same", "next", "external"),
            MusicSourceDiscovery.quickPicks(listOf("same", "next"), listOf("same", "external"), 10) { it })
        assertEquals(listOf("e1"),
            MusicSourceDiscovery.quickPicks(emptyList(), listOf("e1"), 10) { it })
        assertTrue(MusicSourceDiscovery.quickPicks(listOf("x"), emptyList(), 0) { it }.isEmpty())
    }
}
