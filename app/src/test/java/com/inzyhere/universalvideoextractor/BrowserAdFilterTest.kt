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
    fun doesNotBlockLookalikeOrUnlistedHosts() {
        assertFalse(isKnownAdServingHost("notdoubleclick.net"))
        assertFalse(isKnownAdServingHost("doubleclick.net.example.org"))
        assertFalse(isKnownAdServingHost("example.com"))
        assertFalse(isKnownAdServingHost(""))
    }
}
