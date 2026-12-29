package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterPlayerSpeedGestureTest {
    @Test fun temporaryBoostRestoresOwnSelection() {
        var rate = 1.25f
        val latch = MobsterSpeedLatch({ rate }, { rate = it })
        latch.begin()
        assertEquals(2f, rate, 0f)
        assertEquals(MobsterBoostState.Temporary, latch.state)
        latch.end()
        assertEquals(1.25f, rate, 0f)
        assertEquals(MobsterBoostState.Normal, latch.state)
    }

    @Test fun lockSurvivesReleaseAndNextDownwardGestureUnlocks() {
        var rate = 0.75f
        val latch = MobsterSpeedLatch({ rate }, { rate = it })
        latch.begin()
        latch.lockOrRelease()
        latch.end()
        assertEquals(2f, rate, 0f)
        assertEquals(MobsterBoostState.Locked, latch.state)
        latch.begin()
        latch.lockOrRelease()
        latch.end()
        assertEquals(0.75f, rate, 0f)
        assertEquals(MobsterBoostState.Normal, latch.state)
    }

    @Test fun manuallySelectedRateIsNotOverwritten() {
        var rate = 1f
        val latch = MobsterSpeedLatch({ rate }, { rate = it })
        latch.begin()
        latch.lockOrRelease()
        rate = 1.5f
        latch.reset()
        assertEquals(1.5f, rate, 0f)
    }

    @Test fun onlyDownwardDominantDragCanLockSpeed() {
        assertTrue(mobsterSpeedLockDrag(10f, 80f, 64f))
        assertFalse(mobsterSpeedLockDrag(80f, 80f, 64f))
        assertFalse(mobsterSpeedLockDrag(10f, -80f, 64f))
        assertFalse(mobsterSpeedLockDrag(10f, 30f, 64f))
        assertFalse(mobsterSpeedLockDrag(Float.NaN, 80f, 64f))
    }
}
