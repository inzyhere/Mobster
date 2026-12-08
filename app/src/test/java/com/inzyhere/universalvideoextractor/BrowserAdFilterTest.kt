package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class BrowserAdFilterTest {
    @Test
    fun blocksKnownAdDeliveryHostsAndSubdomains() {
        assertTrue(isKnownAdServingHost("doubleclick.net"))
        assertTrue(isKnownAdServingHost("pagead2.googlesyndication.com"))
        assertTrue(isKnownAdServingHost("ads.criteo.com"))
    }

    @Test
    fun blocksKnownThirdPartyTrackingHosts() {
        assertTrue(isKnownTrackingHost("google-analytics.com"))
        assertTrue(isKnownTrackingHost("region1.analytics.google.com"))
        assertTrue(isKnownTrackingHost("metrics.hotjar.com"))
        assertTrue(isKnownTrackingHost("analytics.tiktok.com"))
    }

    @Test
    fun normalizesHostCaseAndTrailingDot() {
        assertTrue(isKnownAdServingHost("ADS.CRITEO.COM."))
        assertTrue(isKnownTrackingHost("Google-Analytics.com"))
    }

    @Test
    fun doesNotBlockLookalikeOrUnlistedHosts() {
        assertFalse(isKnownAdServingHost("notdoubleclick.net"))
        assertFalse(isKnownAdServingHost("doubleclick.net.example.org"))
        assertFalse(isKnownTrackingHost("notgoogle-analytics.com"))
        assertFalse(isKnownTrackingHost("analytics.google.com.example.org"))
        assertFalse(isKnownAdServingHost("example.com"))
        assertFalse(isKnownTrackingHost(""))
    }

    @Test
    fun blocksOnlyHttpSubresourceRequests() {
        assertTrue(shouldBlockBrowserRequest(false, "https", "doubleclick.net"))
        assertTrue(shouldBlockBrowserRequest(false, "http", "metrics.hotjar.com"))
        assertFalse(shouldBlockBrowserRequest(true, "https", "doubleclick.net"))
        assertFalse(shouldBlockBrowserRequest(true, "http", "google-analytics.com"))
        assertFalse(shouldBlockBrowserRequest(false, "file", "doubleclick.net"))
        assertFalse(shouldBlockBrowserRequest(false, "data", "googlesyndication.com"))
        assertFalse(shouldBlockBrowserRequest(false, null, "doubleclick.net"))
    }

    @Test
    fun doesNotBlockNormalOrMediaHosts() {
        assertFalse(shouldBlockBrowserRequest(false, "https", "example.com"))
        assertFalse(shouldBlockBrowserRequest(false, "https", "r1---sn.googlevideo.com"))
        assertFalse(shouldBlockBrowserRequest(false, "https", "cdn.example.org"))
    }
}
