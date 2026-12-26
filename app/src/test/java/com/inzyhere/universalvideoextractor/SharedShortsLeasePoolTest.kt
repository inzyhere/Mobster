package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class SharedShortsLeasePoolTest {
    @Test fun routesReuseEngineAndRejectStaleCallbacks() {
        val calls = mutableListOf<String>()
        val pool = SharedShortsLeasePool<String, Any>(
            { calls += "create:$it"; Any() },
            { calls += "reset" },
            { calls += "dispose" }
        )
        val first = pool.acquire("account-1", Any())
        val second = pool.acquire("account-1", Any())
        assertSame(first.engine, second.engine)
        assertTrue(pool.enter(first))
        val firstEpoch = requireNotNull(pool.epoch(first))
        assertTrue(pool.enter(second))
        assertFalse(pool.owns(first, firstEpoch))
        assertTrue(pool.owns(second))
        assertFalse(pool.release(first))
        assertTrue(pool.owns(second))
        assertTrue(pool.release(second))
        val next = pool.acquire("account-1", Any())
        assertSame(second.engine, next.engine)
        pool.disposeIdle()
        assertTrue(pool.enter(next))
        assertTrue(pool.release(next))
        pool.disposeIdle()
        assertEquals(listOf("create:account-1", "reset", "reset", "reset", "dispose"), calls)
    }

    @Test fun accountChangeDisposesOldEngineAndFencesOldLease() {
        val calls = mutableListOf<String>()
        val pool = SharedShortsLeasePool<String, Any>(
            { calls += "create:$it"; Any() },
            { calls += "reset" },
            { calls += "dispose" }
        )
        val old = pool.acquire("account-1", Any())
        pool.enter(old)
        val epoch = requireNotNull(pool.epoch(old))
        val new = pool.acquire("account-2", Any())
        assertNotSame(old.engine, new.engine)
        assertFalse(pool.enter(old))
        assertTrue(pool.enter(new))
        assertFalse(pool.owns(old, epoch))
        assertFalse(pool.release(old))
        assertTrue(pool.owns(new))
        assertEquals(listOf("create:account-1", "dispose", "create:account-2"), calls)
    }

    @Test fun sameRouteReentryInvalidatesOldEpoch() {
        val pool = SharedShortsLeasePool<String, Any>({ Any() }, {}, {})
        val lease = pool.acquire("account-1", Any())
        pool.enter(lease)
        val epoch = requireNotNull(pool.epoch(lease))
        pool.leave(lease)
        assertFalse(pool.owns(lease, epoch))
        pool.enter(lease)
        assertNotEquals(epoch, pool.epoch(lease))
        assertFalse(pool.owns(lease, epoch))
    }
}
