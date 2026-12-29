package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMediaSurfacePolicyTest {
    @Test fun shortDurationRequiresPortraitMetadata() {
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate("https://www.youtube.com/watch?v=abcdefghijk", 42))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate("https://www.youtube.com/watch?v=abcdefghijk", 42, 1920, 1080))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate("https://example.org/video", 42, 1080, 1920))
    }
    @Test fun nativePortraitClipsFromLegacyMetadata() {
        assertTrue(MobsterMediaSurfacePolicy.nativeShort(12_000L, false, 1080, 1920))
        assertTrue(MobsterMediaSurfacePolicy.nativeShort(56_000L, false, 480, 720))
        assertTrue(MobsterMediaSurfacePolicy.nativeShort(180_000L, true, 0, 0))
        assertFalse(MobsterMediaSurfacePolicy.nativeShort(180_001L, true, 1080, 1920))
        assertFalse(MobsterMediaSurfacePolicy.nativeShort(56_000L, false, 1920, 1080))
        assertFalse(MobsterMediaSurfacePolicy.nativeShort(56_000L, false, 0, 0))
    }
    @Test fun explicitShortRouteAcceptsLandscapeButRejectsLongVideo() {
        val url = "https://www.youtube.com/shorts/abcdefghijk"
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate(url, 0))
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate(url, 181))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate(url, 20, 1280, 720))
    }
    @Test fun unrelatedQueryParameterIsNotShortIdentity() {
        assertFalse(MobsterMediaSurfacePolicy.shortCandidate("https://example.org/watch?next=/shorts/x", 0))
    }
}
