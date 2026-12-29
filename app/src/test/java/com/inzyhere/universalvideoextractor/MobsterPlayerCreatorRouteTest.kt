package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterPlayerCreatorRouteTest {
    @Test fun nativeCreatorUsesStableProfileIdentity() {
        val id = "7e7ffd0f-05ea-48a7-beca-1eabfe44de2b"
        assertEquals(MobsterPlayerCreatorRoute.Native(id),
            MobsterPlayerCreatorRoute.resolve("Mobster", id, "https://example.com/channel", true))
        assertNull(MobsterPlayerCreatorRoute.resolve("Mobster", "name only", "https://example.com", true))
    }

    @Test fun publicCreatorLinksAndStableYoutubeIds() {
        assertEquals(MobsterPlayerCreatorRoute.External("https://video.example/accounts/creator"),
            MobsterPlayerCreatorRoute.resolve("PeerTube", "", "https://video.example/accounts/creator", false))
        val id = "UC" + "a".repeat(22)
        assertEquals(MobsterPlayerCreatorRoute.External("https://www.youtube.com/channel/$id"),
            MobsterPlayerCreatorRoute.resolve("YouTube", id, "", false))
    }

    @Test fun unsafeOrMissingLinksAreNotNavigated() {
        for (link in listOf("javascript:alert(1)", "file:///etc/passwd",
            "https://user@video.example/channel", "https://video.example:8443/channel")) {
            assertNull(MobsterPlayerCreatorRoute.resolve("Video", "", link, false))
        }
    }
}
