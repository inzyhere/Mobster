package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterProfileRouteTest {
    private fun id(n: Int) = "00000000-0000-4000-8000-%012d".format(n)

    @Test fun repeatedTapDoesNotStackAnotherRoute() {
        val initial = listOf(id(1), id(2))
        assertSame(initial, mobsterProfilePush(initial, id(2)))
        assertEquals(listOf(id(2), id(1)), mobsterProfilePush(initial, id(1)))
    }

    @Test fun stackIsBoundedAndInvalidTargetsDoNotOpen() {
        val initial = (1..12).map(::id)
        assertSame(initial, mobsterProfilePush(initial, "invalid"))
        val next = mobsterProfilePush(initial, id(13))
        assertEquals(12, next.size)
        assertEquals(id(2), next.first())
        assertEquals(id(13), next.last())
        assertNull(mobsterProfileId(null))
        assertNull(mobsterProfileId("1-1-1-1-1"))
    }
}
