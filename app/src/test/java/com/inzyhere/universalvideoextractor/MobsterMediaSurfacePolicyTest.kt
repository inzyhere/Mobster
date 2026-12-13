package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMediaSurfacePolicyTest {
    @Test fun shortDurationAcceptsAnyAspectRatio() {
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate("https://www.youtube.com/watch?v=abcdefghijk", 42))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate("https://www.youtube.com/watch?v=abcdefghijk", 42, 1920, 1080))
        assertTrue(MobsterMediaSurfacePolicy.shortCandidate("https://example.org/video", 42, 1080, 1920))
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
