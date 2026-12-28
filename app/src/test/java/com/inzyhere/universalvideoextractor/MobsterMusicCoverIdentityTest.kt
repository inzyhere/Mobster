package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMusicCoverIdentityTest {
    private val api = "https://api.example.test"
    private val id = "12345678-1234-4234-8234-123456789abc"
    @Test fun catalogueAndUploadShareCoverIdentity() {
        val asset = "$api/v1/community/assets/$id"
        assertEquals(asset, nativeMusicCoverReference("mobster-audio:$id", api))
        assertEquals(asset, nativeMusicCoverReference(asset, "$api/"))
        val post = "$api/v1/community/media/$id"
        assertEquals(post, nativeMusicCoverReference(post, api))
    }
    @Test fun noExternalStreamsOrMalformedIdentifiersBecomeCoverGrants() {
        listOf("https://other.test/v1/community/assets/$id", "$api/v1/community/assets/$id?token=secret",
            "mobster-audio:1-2-3-4-5", "content://local/audio/1", "$api/v1/community/assets/$id/extra").forEach {
            assertNull(nativeMusicCoverReference(it, api))
        }
        assertNull(nativeMusicCoverReference("mobster-audio:$id", "https://user@api.example.test"))
    }
    @Test fun noAudioBytesAreReadForCoverFallback() {
        assertFalse(nativePosterCanReadMedia("audio", false))
        assertFalse(nativePosterCanReadMedia("audio", true))
        assertFalse(nativePosterCanReadMedia("video", true))
        assertTrue(nativePosterCanReadMedia("video", false))
        assertFalse(nativePosterCanReadMedia("image", false))
    }
}
