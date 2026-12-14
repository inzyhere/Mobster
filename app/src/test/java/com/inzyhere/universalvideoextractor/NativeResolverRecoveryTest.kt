package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.TimeoutCancellationException
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class NativeResolverRecoveryTest {
    @Test fun forcedRefreshCanJoinFreshReplacementButNotOriginalEntry() {
        assertTrue(canReuseResolvedEntry(false, false, 100L, 99L))
        assertFalse(canReuseResolvedEntry(true, false, 100L, 99L))
        assertTrue(canReuseResolvedEntry(true, true, 100L, 99L))
        assertFalse(canReuseResolvedEntry(true, true, 100L, 100L))
        assertFalse(canReuseResolvedEntry(false, true, 100L, 101L))
    }

    @Test fun shortestSignedTrackLifetimeControlsCache() {
        val now = 1_800_000_000_000L
        val payload = JSONObject()
            .put("video_url", "https://example.org/video?expire=1800000060")
            .put("audio_url", "https://example.org/audio?expires=1800000015")
        assertEquals(10_000L, PlaybackStreamResolver.cacheTtlMs(payload, now))
        assertEquals(0L, PlaybackStreamResolver.cacheTtlMs(payload, now + 11_000L))
    }

    @Test fun queueTimeoutDoesNotExhaustPermitsOrPoisonProvider() = runBlocking {
        val entered = CompletableDeferred<Unit>()
        val release = CompletableDeferred<Unit>()
        val adapter = object : MobsterExtractionEngine.ProviderAdapter {
            override val id = "fixture"
            override fun canHandle(uri: Uri) = true
            override suspend fun extract(request: MobsterExtractionEngine.Request): MobsterExtractionEngine.Attempt {
                if (request.sourceUrl.endsWith("/hold")) {
                    entered.complete(Unit)
                    release.await()
                }
                return MobsterExtractionEngine.Attempt.Success(
                    MobsterExtractionEngine.Descriptor(id, request.sourceUrl, mediaUrl = "https://example.org/video.mp4",
                        deliveryType = MobsterExtractionEngine.DeliveryType.PROGRESSIVE))
            }
        }
        val engine = MobsterExtractionEngine.Engine(MobsterExtractionEngine.ProviderRegistry(listOf(adapter)),
            maxConcurrentExtractions = 1, adapterTimeoutMs = 5_000L, adapterQueueTimeoutMs = 50L)
        val first = async { engine.resolve(MobsterExtractionEngine.Request("https://example.org/hold")) }
        try {
            entered.await()
            val queued = engine.resolve(MobsterExtractionEngine.Request("https://example.org/queued"))
            assertTrue(queued is MobsterExtractionEngine.Attempt.Failure)
            assertEquals("provider_queue_timeout", (queued as MobsterExtractionEngine.Attempt.Failure).code)
            assertTrue(queued.retryable)
        } finally {
            release.complete(Unit)
        }
        assertTrue(first.await() is MobsterExtractionEngine.Attempt.Success)
        assertTrue(engine.resolve(MobsterExtractionEngine.Request("https://example.org/next")) is MobsterExtractionEngine.Attempt.Success)
    }

    @Test fun callerTimeoutPropagatesAndPermitIsReusable() = runBlocking {
        val adapter = object : MobsterExtractionEngine.ProviderAdapter {
            override val id = "fixture"
            override fun canHandle(uri: Uri) = true
            override suspend fun extract(request: MobsterExtractionEngine.Request): MobsterExtractionEngine.Attempt {
                if (request.sourceUrl.endsWith("/slow")) delay(2_000L)
                return MobsterExtractionEngine.Attempt.Success(
                    MobsterExtractionEngine.Descriptor(id, request.sourceUrl, mediaUrl = "https://example.org/video.mp4",
                        deliveryType = MobsterExtractionEngine.DeliveryType.PROGRESSIVE))
            }
        }
        val engine = MobsterExtractionEngine.Engine(MobsterExtractionEngine.ProviderRegistry(listOf(adapter)),
            maxConcurrentExtractions = 1, adapterTimeoutMs = 5_000L, adapterQueueTimeoutMs = 100L)
        try {
            withTimeout(50L) { engine.resolve(MobsterExtractionEngine.Request("https://example.org/slow")) }
            fail("Caller timeout must propagate")
        } catch (_: TimeoutCancellationException) { }
        assertTrue(engine.resolve(MobsterExtractionEngine.Request("https://example.org/next")) is MobsterExtractionEngine.Attempt.Success)
    }
}
