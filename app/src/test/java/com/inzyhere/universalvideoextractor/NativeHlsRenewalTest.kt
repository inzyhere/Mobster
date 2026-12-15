package com.inzyhere.universalvideoextractor

import java.io.IOException
import java.net.URI
import java.util.Base64
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.*
import org.junit.Test

class NativeHlsRenewalTest {
    private val origin = URI("https://api.example")
    private val pkg = "11111111-1111-4111-8111-111111111111"
    private val asset = "22222222-2222-4222-8222-222222222222"
    private val viewer = "33333333-3333-4333-8333-333333333333"
    private val other = "44444444-4444-4444-8444-444444444444"
    private fun url(expiry: Long = 1300, relative: String = "master.m3u8",
                    packageId: String = pkg, who: String = viewer,
                    target: String = asset): URI {
        val claims = "[\"$packageId\",\"$target\",\"$who\",\"catalogue_asset\",\"$target\",$expiry]"
        val body = Base64.getUrlEncoder().withoutPadding().encodeToString(claims.toByteArray())
        return URI("$origin/v1/media/hls/$body." + "a".repeat(43) + "/$relative")
    }

    private inner class Fixture {
        var now = 0L
        val calls = AtomicInteger()
        var fresh: NativeHlsRenewal.Fresh? = NativeHlsRenewal.Fresh(url(1500).toString(), 300)
        val renewal = NativeHlsRenewal(origin, viewer, "catalogue_asset", asset,
            { now }, { 1L }, 300_000L) { calls.incrementAndGet(); fresh }
        fun rejects(uri: URI) {
            assertTrue(runCatching { renewal.resolve(uri) }.exceptionOrNull() is IOException)
        }
    }

    @Test fun freshSourceDoesNotRenewAndMonotonicDeadlineIgnoresWallClock() {
        val f = Fixture()
        assertEquals(url(), f.renewal.resolve(url()))
        assertEquals(0, f.calls.get())
        f.now = 210_000L
        assertEquals(url(1500), f.renewal.resolve(url()))
        assertEquals(1, f.calls.get())
    }

    @Test fun concurrentSegmentOpensReuseOneFreshCapability() {
        val f = Fixture()
        f.renewal.resolve(url())
        f.now = 211_000L
        val pool = Executors.newFixedThreadPool(8)
        try {
            val futures = (1..100).map {
                pool.submit<URI> { f.renewal.resolve(url(relative = "720/seg012.ts")) }
            }
            assertTrue(futures.all { it.get() == url(1500, "720/seg012.ts") })
            assertEquals(url(1500, "480/index.m3u8"),
                f.renewal.resolve(url(relative = "480/index.m3u8")))
            assertEquals(1, f.calls.get())
        } finally { pool.shutdown() }
    }

    @Test fun failedRenewalBacksOffAndNeverUsesInsufficientLifetime() {
        val f = Fixture()
        f.renewal.resolve(url())
        f.fresh = null
        f.now = 210_000L
        assertEquals(url(), f.renewal.resolve(url()))
        f.now = 211_000L
        assertEquals(url(), f.renewal.resolve(url()))
        assertEquals(1, f.calls.get())
        f.now = 235_000L
        f.rejects(url())
        assertEquals(2, f.calls.get())
    }

    @Test fun changedPackageAndForeignContextAreRejected() {
        val f = Fixture()
        f.rejects(url(who = other))
        f.rejects(url(target = other))
        f.rejects(URI(url().toString() + "?extra=1"))
        f.rejects(URI(url().toString().replace("api.example", "evil.example")))
        f.renewal.resolve(url())
        f.fresh = NativeHlsRenewal.Fresh(url(1500, packageId = other).toString(), 300)
        f.now = 235_000L
        f.rejects(url())
        f.rejects(url(packageId = other))
    }

    @Test fun resumeAfterExpiryRefreshesBeforeOpening() {
        val f = Fixture()
        f.now = 600_000L
        assertEquals(url(1500), f.renewal.resolve(url()))
        assertEquals(1, f.calls.get())
    }
}
