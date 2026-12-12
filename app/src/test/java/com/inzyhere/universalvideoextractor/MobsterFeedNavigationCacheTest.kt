package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterFeedNavigationCacheTest {
    @Test fun largeFeedWindowKeepsVisibleAnchor() {
        val rows = (0..999).map { it.toString() }
        val restored = MobsterFeedRestore.window(rows, "10") { it }
        assertEquals(200, restored.size)
        assertTrue("10" in restored)
        assertTrue("999" in MobsterFeedRestore.window(rows, "999") { it })
    }

    @Test fun expiresAndIsolatesInstances() {
        var now = 10L
        val cache = MobsterFeedNavigationCache { now }
        cache.write("home", "rows")
        assertEquals("rows", cache.read("home", String::class.java, 100))
        assertNull(cache.read("live", String::class.java, 100))
        assertNull(MobsterFeedNavigationCache { now }.read("home", String::class.java))
        now += 101
        assertNull(cache.read("home", String::class.java, 100))
    }

    @Test fun onlyKnownPublicPageRoutesCanBeRestored() {
        assertTrue(MobsterFeedRestore.publicPage("https://www.youtube.com/watch?v=abcdefghijk"))
        assertTrue(MobsterFeedRestore.publicPage("https://youtu.be/abcdefghijk"))
        assertFalse(MobsterFeedRestore.publicPage("https://www.youtube.com/watch?v=abcdefghijk&token=secret"))
        assertFalse(MobsterFeedRestore.publicPage("https://cdn.example.org/video.mp4"))
        assertFalse(MobsterFeedRestore.publicPage("https://www.youtube.com.evil.test/watch?v=abcdefghijk"))
        assertEquals("", MobsterFeedRestore.publicArtwork("https://i.ytimg.com/a?token=secret"))
    }

    @Test fun stableAnchorLookupFallsBackToStart() {
        assertEquals(1, MobsterFeedRestore.index(listOf("a", "b"), "b") { it })
        assertEquals(0, MobsterFeedRestore.index(listOf("a", "b"), "missing") { it })
    }
}
