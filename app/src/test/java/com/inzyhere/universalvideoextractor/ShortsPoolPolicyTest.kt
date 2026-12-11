package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class ShortsPoolPolicyTest {
    @Test fun mp4EligibilityIsExplicit() {
        assertTrue(ShortsPoolPolicy.progressiveMp4("https://example.org/a.mp4?token=x", ""))
        assertTrue(ShortsPoolPolicy.progressiveMp4("https://example.org/a", "video/mp4"))
        assertFalse(ShortsPoolPolicy.progressiveMp4("https://example.org/a.m3u8", "video/mp4"))
        assertFalse(ShortsPoolPolicy.progressiveMp4("http://example.org/a.mp4", "video/mp4"))
        assertFalse(ShortsPoolPolicy.progressiveMp4("https://example.org/a.mp4", "audio/mp4"))
    }

    @Test fun conservativeDeviceAndNetworkGate() {
        assertTrue(ShortsPoolPolicy.allow(256, 512, false, true, true, 2))
        assertFalse(ShortsPoolPolicy.allow(128, 1024, false, true, true, 2))
        assertFalse(ShortsPoolPolicy.allow(256, 511, false, true, true, 2))
        assertFalse(ShortsPoolPolicy.allow(256, 1024, true, true, true, 2))
        assertFalse(ShortsPoolPolicy.allow(256, 1024, false, false, true, 2))
        assertFalse(ShortsPoolPolicy.allow(256, 1024, false, true, false, 2))
        assertFalse(ShortsPoolPolicy.allow(256, 1024, false, true, true, 1))
    }
}
