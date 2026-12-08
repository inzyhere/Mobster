package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BrowserAdFilterTest {
    @Test
    fun blocksKnownAdDeliveryHostsAndSubdomains() {
        assertTrue(BrowserRequestFilter.isKnownAdServingHost("doubleclick.net"))
        assertTrue(BrowserRequestFilter.isKnownAdServingHost("pagead2.googlesyndication.com"))
        assertTrue(BrowserRequestFilter.isKnownAdServingHost("ads.criteo.com"))
    }

    @Test
    fun blocksKnownThirdPartyTrackingHosts() {
        assertTrue(BrowserRequestFilter.isKnownTrackingHost("google-analytics.com"))
        assertTrue(BrowserRequestFilter.isKnownTrackingHost("region1.analytics.google.com"))
        assertTrue(BrowserRequestFilter.isKnownTrackingHost("metrics.hotjar.com"))
        assertTrue(BrowserRequestFilter.isKnownTrackingHost("analytics.tiktok.com"))
    }

    @Test
    fun normalizesHostCaseAndTrailingDot() {
        assertTrue(BrowserRequestFilter.isKnownAdServingHost("ADS.CRITEO.COM."))
        assertTrue(BrowserRequestFilter.isKnownTrackingHost("Google-Analytics.com"))
    }

    @Test
    fun doesNotBlockLookalikeOrUnlistedHosts() {
        assertFalse(BrowserRequestFilter.isKnownAdServingHost("notdoubleclick.net"))
        assertFalse(BrowserRequestFilter.isKnownAdServingHost("doubleclick.net.example.org"))
        assertFalse(BrowserRequestFilter.isKnownTrackingHost("notgoogle-analytics.com"))
        assertFalse(BrowserRequestFilter.isKnownTrackingHost("analytics.google.com.example.org"))
        assertFalse(BrowserRequestFilter.isKnownAdServingHost("example.com"))
        assertFalse(BrowserRequestFilter.isKnownTrackingHost(""))
    }

    @Test
    fun blocksOnlyHttpSubresourceRequests() {
        assertTrue(BrowserRequestFilter.shouldBlock(false, "https", "doubleclick.net"))
        assertTrue(BrowserRequestFilter.shouldBlock(false, "http", "metrics.hotjar.com"))
        assertFalse(BrowserRequestFilter.shouldBlock(true, "https", "doubleclick.net"))
        assertFalse(BrowserRequestFilter.shouldBlock(true, "http", "google-analytics.com"))
        assertFalse(BrowserRequestFilter.shouldBlock(false, "file", "doubleclick.net"))
        assertFalse(BrowserRequestFilter.shouldBlock(false, "data", "googlesyndication.com"))
        assertFalse(BrowserRequestFilter.shouldBlock(false, null, "doubleclick.net"))
    }

    @Test
    fun recognizesExistingMediaRequestPatterns() {
        assertTrue(BrowserRequestFilter.isMediaCandidate(
            "r1---sn.googlevideo.com", "/videoplayback", "itag=18"
        ))
        assertTrue(BrowserRequestFilter.isMediaCandidate(
            "cdn.example.org", "/videos/clip.m3u8", ""
        ))
        assertTrue(BrowserRequestFilter.isMediaCandidate(
            "cdn.example.org", "/stream", "mime=video%2Fmp4"
        ))
        assertFalse(BrowserRequestFilter.isMediaCandidate(
            "example.com", "/article", ""
        ))
    }

    @Test
    fun doesNotBlockNormalOrMediaHosts() {
        assertFalse(BrowserRequestFilter.shouldBlock(false, "https", "example.com"))
        assertFalse(BrowserRequestFilter.shouldBlock(false, "https", "r1---sn.googlevideo.com"))
        assertFalse(BrowserRequestFilter.shouldBlock(false, "https", "cdn.example.org"))
    }
}
