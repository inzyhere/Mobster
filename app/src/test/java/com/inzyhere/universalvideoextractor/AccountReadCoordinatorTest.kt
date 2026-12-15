package com.inzyhere.universalvideoextractor

import kotlinx.coroutines.*
import java.util.concurrent.atomic.AtomicInteger
import org.junit.Assert.*
import org.junit.Test

class AccountReadCoordinatorTest {
    @Test fun onlyAuditedMetadataReadsAreParallel() {
        assertTrue(parallelAccountRead("GET", "/me/profile"))
        assertTrue(parallelAccountRead("GET", "/me/notifications?summary=1"))
        assertTrue(parallelAccountRead("GET", "/me/recommendations/hidden-creators"))
        for (path in listOf("/feed", "/me/credentials", "/me/profile?extra=1",
            "/feed/music/x/playback", "/auth/refresh", "/me/storage/uploads/abc/publish")) {
            assertFalse(parallelAccountRead("GET",path))
        }
        assertFalse(parallelAccountRead("POST", "/me/profile"))
    }

    @Test fun rotationMutationAndIdentityHaveDistinctFences() {
        val fence = AccountReadFence()
        val first = fence.stamp()
        fence.credentialChanged()
        assertTrue(fence.sameData(first))
        assertNotEquals(first,fence.stamp())
        fence.mutationStarted()
        assertTrue(fence.sameSession(first))
        assertFalse(fence.sameData(first))
        fence.sessionChanged()
        assertFalse(fence.sameSession(first))
    }

    @Test fun concurrentReadsShareOnlyAnActiveFetch() = runBlocking {
        val key = AccountReadFlights.Key(AccountReadFence().stamp(), "/me/profile")
        val flights = AccountReadFlights()
        val count = AtomicInteger()
        val release = CompletableDeferred<Unit>()
        val leader = async(start=CoroutineStart.UNDISPATCHED) {
            flights.execute(key) { count.incrementAndGet(); release.await(); "ok" }
        }
        val followers = List(100) {
            async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { error("duplicate") } }
        }
        release.complete(Unit)
        assertEquals("ok",leader.await())
        assertTrue(followers.awaitAll().all { it=="ok" })
        assertEquals(1,count.get())
        assertEquals("fresh",flights.execute(key) { count.incrementAndGet(); "fresh" })
        assertEquals(2,count.get())
    }

    @Test fun followerCancellationDoesNotCancelLeader() = runBlocking {
        val key = AccountReadFlights.Key(AccountReadFence().stamp(), "/me/profile")
        val flights = AccountReadFlights()
        val gate = CompletableDeferred<Unit>()
        val leader = async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { gate.await(); "leader" } }
        val follower = async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { error("duplicate") } }
        follower.cancelAndJoin()
        gate.complete(Unit)
        assertEquals("leader",leader.await())
    }

    @Test fun cancelledLeaderAllowsReplacement() = runBlocking {
        val key = AccountReadFlights.Key(AccountReadFence().stamp(), "/me/profile")
        val flights = AccountReadFlights()
        val leader = async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { awaitCancellation() } }
        val follower = async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { "replacement" } }
        leader.cancelAndJoin()
        assertEquals("replacement",follower.await())
    }

    @Test fun sharedErrorDoesNotPoisonLaterReads() = runBlocking {
        val key = AccountReadFlights.Key(AccountReadFence().stamp(), "/me/profile")
        val flights = AccountReadFlights()
        val gate = CompletableDeferred<Unit>()
        val leader = async(start=CoroutineStart.UNDISPATCHED) {
            runCatching { flights.execute(key) { gate.await(); throw IllegalStateException("test failure") } }
        }
        val follower = async(start=CoroutineStart.UNDISPATCHED) {
            runCatching { flights.execute(key) { error("duplicate") } }
        }
        gate.complete(Unit)
        assertEquals("test failure",leader.await().exceptionOrNull()?.message)
        assertEquals("test failure",follower.await().exceptionOrNull()?.message)
        assertEquals("recovered",flights.execute(key) { "recovered" })
    }

    @Test fun distinctGenerationsNeverShareFlights() = runBlocking {
        val fence = AccountReadFence()
        val key = AccountReadFlights.Key(fence.stamp(), "/me/profile")
        val flights = AccountReadFlights()
        val gate = CompletableDeferred<Unit>()
        val leader = async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { gate.await(); "old" } }
        fence.credentialChanged()
        assertEquals("rotated",flights.execute(key.copy(stamp=fence.stamp())) { "rotated" })
        fence.mutationStarted()
        assertEquals("new-data",flights.execute(key.copy(stamp=fence.stamp())) { "new-data" })
        fence.sessionChanged()
        assertEquals("new-session",flights.execute(key.copy(stamp=fence.stamp())) { "new-session" })
        gate.complete(Unit)
        assertEquals("old",leader.await())
    }

    @Test fun capacityFallbackDoesNotWaitForUnrelatedRead() = runBlocking {
        val key = AccountReadFlights.Key(AccountReadFence().stamp(), "/me/profile")
        val flights = AccountReadFlights(1)
        val gate = CompletableDeferred<Unit>()
        val leader = async(start=CoroutineStart.UNDISPATCHED) { flights.execute(key) { gate.await(); "one" } }
        assertEquals("two",flights.execute(key.copy(path="/me/notifications?summary=1")) { "two" })
        gate.complete(Unit)
        assertEquals("one",leader.await())
    }

    @Test fun playbackEpochChangesOnlyOnSessionReplacement() {
        val fence = AccountReadFence()
        val initial = fence.sessionGeneration.value
        repeat(100) { fence.credentialChanged(); fence.mutationStarted() }
        assertEquals(initial, fence.sessionGeneration.value)
        repeat(1000) {
            val stamp = fence.stamp()
            fence.sessionChanged()
            assertEquals(stamp.session + 1, fence.sessionGeneration.value)
            assertFalse(fence.sameSession(stamp))
        }
    }

}
