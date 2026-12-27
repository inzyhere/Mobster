package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMediaSurfacePolicyTest {
    private val url = "https://example.org/video"
    @Test fun durationAndDisplayedAspectBothMatter() {
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(url, 42))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(url, 42, 1920, 1080))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(url, 42, 1080, 1080))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate(url, 42, 1080, 1920))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate(url, 180, 1080, 1920))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(url, 181, 1080, 1920))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(url, 0, 1080, 1920))
        assertEquals(false, MobsterMediaSurfacePolicy.measuredShort(180001L, 1080, 1920))
    }

    @Test fun canonicalShortIsFallbackNotOverrideOfMeasuredVideo() {
        val shortUrl = "https://www.youtube.com/shorts/abcdefghijk"
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate(shortUrl, 0))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(shortUrl, 181))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(shortUrl, 20, 1280, 720))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate(shortUrl, 20, 720, 1280))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate("https://example.org/watch?next=/shorts/x", 0))
    }

    @Test fun rotationUsesDisplayedNotEncodedDimensions() {
        assertEquals(true, PlaybackVideoMetadata.fromEncodedDimensions(43_000, 1920, 1080, 90).short)
        assertEquals(true, PlaybackVideoMetadata.fromEncodedDimensions(43_000, 1920, 1080, 270).short)
        assertEquals(false, PlaybackVideoMetadata.fromEncodedDimensions(43_000, 1080, 1920, 90).short)
        assertEquals(false, PlaybackVideoMetadata.fromEncodedDimensions(180_001, 1920, 1080, 90).short)
    }

    @Test fun missingOrLegacyFlagNeverBlocksRouting() {
        assertFalse(MobsterMediaSurfacePolicy.nativeShort(null, null, 43_000L))
        assertTrue(MobsterMediaSurfacePolicy.nativeShort(true, null, 43_000L))
        assertTrue(MobsterMediaSurfacePolicy.nativeShort(true, false, 43_000L))
        assertFalse(MobsterMediaSurfacePolicy.nativeShort(false, true, 43_000L))
        assertTrue(MobsterMediaSurfacePolicy.nativeShort(null, true, 43_000L))
        assertFalse(MobsterMediaSurfacePolicy.nativeShort(true, true, 180_001L))
    }
}
