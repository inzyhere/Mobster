package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class MobsterPlaybackAvatarPolicyTest {
    @Test fun keepsExplicitSecureCreatorImages() {
        assertEquals("https://yt3.ggpht.com/channel-photo", validatedPlaybackAvatar("https://yt3.ggpht.com/channel-photo"))
        assertEquals("https://cdn.example.org/avatar.png", validatedPlaybackAvatar("https://cdn.example.org/avatar.png"))
    }

    @Test fun rejectsMissingLocalOrCredentialBearingUrls() {
        for (url in listOf(null, "", "http://cdn.example.org/avatar", "content://media/image/1",
            "https://localhost/image", "https://127.0.0.1/image", "https://user:pass@cdn.example.org/a",
            "https://cdn.example.org:444/a", "file:///private/photo", "https://intranet.local/a")) {
            assertEquals(url, "", validatedPlaybackAvatar(url))
        }
    }
}
