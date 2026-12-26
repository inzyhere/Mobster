package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class ShortsNativeOwnershipTest {
    @Test fun aNewRoutePausesOldRouteAndStaleReleaseCannotRevokeNewOne() {
        val owner = ShortsNativeOwnership()
        val first = Any()
        val second = Any()
        val paused = mutableListOf<String>()
        owner.claim(first) {
            paused += "first"
            owner.release(first)
        }
        owner.claim(second) { paused += "second" }
        owner.release(first)
        owner.revoke()
        owner.revoke()
        assertEquals(listOf("first", "second"), paused)
    }

    @Test fun onlyNewestForegroundRouteMayPlayAndOldRouteCannotRevokeIt() {
        val native = ShortsNativeOwnership()
        val routes = ShortsForegroundOwnership(native)
        val first = Any()
        val second = Any()
        val paused = mutableListOf<String>()
        routes.enter(first)
        native.claim(first) { paused += "first" }
        routes.enter(second)
        check(!routes.owns(first) && routes.owns(second))
        native.claim(second) { paused += "second" }
        routes.leave(first)
        check(routes.owns(second))
        routes.leave(second)
        check(routes.owner.value == null)
        assertEquals(listOf("first", "second"), paused)
    }

    @Test fun repeatedClaimAndNormalReleaseDoNotPauseAnUnrelatedOwner() {
        val owner = ShortsNativeOwnership()
        val first = Any()
        val paused = mutableListOf<String>()
        owner.claim(first) { paused += "first" }
        owner.claim(first) { paused += "duplicate" }
        owner.release(first)
        owner.revoke()
        assertEquals(emptyList<String>(), paused)
    }
}
