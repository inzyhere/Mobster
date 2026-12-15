package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class ShortsAdaptiveOwnerTest {
    @Test fun handoffReleasesOldControllerBeforeAttachingNewOne() {
        val events = mutableListOf<String>()
        val primary = Any()
        val spare = Any()
        val owner = ShortsAdaptiveOwner<Any, String> { events.add("release:$it") }
        owner.bind(primary) { events.add("attach:primary"); "primary" }
        owner.bind(spare) { events.add("attach:spare"); "spare" }
        owner.bind(primary) { events.add("attach:primary2"); "primary2" }
        assertEquals(listOf("attach:primary", "release:primary", "attach:spare",
            "release:spare", "attach:primary2"), events)
        assertEquals("primary2", owner.controller)
    }

    @Test fun samePlayerRetainsControllerAndInactiveDisposalCannotDetachIt() {
        val primary = Any()
        val spare = Any()
        val releases = mutableListOf<Any>()
        val owner = ShortsAdaptiveOwner<Any, Any> { releases.add(it) }
        val active = owner.bind(primary) { Any() }
        assertSame(active, owner.bind(primary) { error("unexpected duplicate controller") })
        owner.clearIfOwnedBy(spare)
        assertSame(active, owner.controller)
        assertTrue(releases.isEmpty())
        owner.clear()
        owner.clear()
        assertNull(owner.controller)
        assertEquals(listOf(active), releases)
    }

    @Test fun failedAttachDoesNotRetainReleasedController() {
        val first = Any()
        val second = Any()
        val releases = mutableListOf<String>()
        val owner = ShortsAdaptiveOwner<Any, String> { releases.add(it) }
        owner.bind(first) { "first" }
        try {
            owner.bind(second) { error("attach failed") }
            fail("expected failure")
        } catch (_: IllegalStateException) {
            assertNull(owner.controller)
        }
        assertEquals("second", owner.bind(second) { "second" })
        owner.clearIfOwnedBy(first)
        assertEquals("second", owner.controller)
        owner.clearIfOwnedBy(second)
        assertEquals(listOf("first", "second"), releases)
    }
}
