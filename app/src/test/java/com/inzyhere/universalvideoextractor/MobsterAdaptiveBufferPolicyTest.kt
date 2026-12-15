package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterAdaptiveBufferPolicyTest {
    private fun policy(live: Boolean = false, high: Boolean = false, medium: Boolean = false,
                       unstable: Boolean = false, fast: Boolean = false) =
        MobsterAdaptiveBufferPolicy.select(live, high, medium, unstable, fast)

    @Test fun liveReserveRemainsLatencyBounded() {
        assertEquals(6_500, policy(live = true).maxMs)
        assertEquals(8_000, policy(live = true, unstable = true).maxMs)
        assertEquals(4_000, policy(live = true, high = true, unstable = true).maxMs)
    }

    @Test fun memoryPressureWinsOverDeliverySignals() {
        for (live in listOf(false, true)) {
            val p = policy(live = live, high = true, medium = true, unstable = true)
            assertEquals(4 * 1024 * 1024, p.targetBytes)
            assertFalse(p.prioritizeTimeOverSize)
            assertEquals(if (live) 1_000 else 2_000, p.minMs)
        }
        assertEquals(7 * 1024 * 1024, policy(medium = true).targetBytes)
    }

    @Test fun vodRecoveryAndFastDeliveryKeepDistinctPolicies() {
        assertEquals(24_000, policy(unstable = true).maxMs)
        assertEquals(1_500, policy(unstable = true).rebufferMs)
        assertEquals(350, policy(fast = true).startupMs)
        assertEquals(16_000, policy(fast = true).maxMs)
        assertEquals(20_000, policy().maxMs)
    }

    @Test fun allSignalCombinationsKeepBoundedThresholds() {
        for (bits in 0 until 32) {
            val p = policy(bits and 1 != 0, bits and 2 != 0, bits and 4 != 0,
                bits and 8 != 0, bits and 16 != 0)
            assertTrue(p.minMs in 500..30_000)
            assertTrue(p.maxMs in p.minMs..45_000)
            assertTrue(p.startupMs in 0..p.minMs)
            // The load control clamps recovery to the minimum buffer.
            assertTrue(p.rebufferMs in 0..1_500)
            assertTrue(p.targetBytes in (4*1024*1024)..(12*1024*1024))
        }
    }
}
