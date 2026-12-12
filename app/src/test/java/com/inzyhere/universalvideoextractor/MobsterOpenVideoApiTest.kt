package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterOpenVideoApiTest {
    @Test fun onlyPublicHttpsSourceShape() {
        assertTrue(MobsterOpenVideoApi.safeSourcePage("https://video.example.org/w/abc"))
        listOf("http://video.example.org/w/abc", "https://127.0.0.1/a",
            "https://host.local/a", "https://user@video.example.org/a",
            "https://video.example.org:8443/a", "https://video.example.org/a?q=x",
            "https://video.example.org/a#fragment").forEach {
            assertFalse(it, MobsterOpenVideoApi.safeSourcePage(it))
        }
    }

    @Test fun liveAndHomeAreNotInterchangeable() {
        val home = MobsterProviderFeedApi.Source.HOME_VIDEO
        val live = MobsterProviderFeedApi.Source.LIVE_VIDEO
        assertTrue(MobsterOpenVideoApi.eligibleState(home, "none"))
        assertFalse(MobsterOpenVideoApi.eligibleState(home, "live"))
        assertTrue(MobsterOpenVideoApi.eligibleState(live, "live"))
        assertTrue(MobsterOpenVideoApi.eligibleState(live, "upcoming"))
        assertFalse(MobsterOpenVideoApi.eligibleState(live, "none"))
    }
}
