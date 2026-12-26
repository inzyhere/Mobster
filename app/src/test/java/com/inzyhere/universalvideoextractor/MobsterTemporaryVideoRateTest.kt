package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class MobsterTemporaryVideoRateTest {
    @Test fun holdAndReleaseRestoresSelectedSpeed() {
        var rate = 1.25f
        val state = MobsterTemporaryVideoRate({ rate }, { rate = it })
        state.start()
        assertEquals(2f, rate, 0f)
        state.finish()
        assertEquals(1.25f, rate, 0f)
    }

    @Test fun finishWithoutSuccessfulHoldIsNoOp() {
        var rate = .75f
        val state = MobsterTemporaryVideoRate({ rate }, { rate = it })
        state.finish()
        assertEquals(.75f, rate, 0f)
    }

    @Test fun repeatedStartAndCleanupDoesNotLoseOriginalRate() {
        var rate = 1.5f
        val state = MobsterTemporaryVideoRate({ rate }, { rate = it })
        state.start()
        state.start()
        state.finish()
        state.finish()
        assertEquals(1.5f, rate, 0f)
    }

    @Test fun separateSpeedSelectionWins() {
        var rate = 1f
        val state = MobsterTemporaryVideoRate({ rate }, { rate = it })
        state.start()
        rate = 1.75f
        state.finish()
        assertEquals(1.75f, rate, 0f)
    }
}
