package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterWatchGesturePolicyTest {
    @Test fun landscapeExitIsNotMinimize() {
        assertEquals(MobsterWatchGesture.EXIT_FULLSCREEN, mobsterWatchGesture(true, 90f, 0f))
        assertEquals(MobsterWatchGesture.MINIMIZE, mobsterWatchGesture(false, 90f, 0f))
        assertEquals(MobsterWatchGesture.ENTER_FULLSCREEN, mobsterWatchGesture(false, -90f, 0f))
        assertEquals(MobsterWatchGesture.KEEP_WATCH, mobsterWatchGesture(true, -90f, 0f))
        assertEquals(MobsterWatchGesture.KEEP_WATCH, mobsterWatchGesture(false, 10f, 10f))
    }

    @Test fun pinchingHasContinuousBoundedScale() {
        assertEquals(1.2f, mobsterContinuousZoom(1f, 1.2f), .001f)
        assertEquals(1.44f, mobsterContinuousZoom(1.2f, 1.2f), .001f)
        assertEquals(3f, mobsterContinuousZoom(2f, 2f), .001f)
        assertEquals(1f, mobsterContinuousZoom(1.1f, .1f), .001f)
    }

    @Test fun scrubLiftChangesSensitivityAndBounds() {
        assertEquals(60_000L, mobsterFineSeek(50_000L, 10f, 100f, 100_000L, 0f))
        assertEquals(52_500L, mobsterFineSeek(50_000L, 10f, 100f, 100_000L, 60f))
        assertEquals(51_000L, mobsterFineSeek(50_000L, 10f, 100f, 100_000L, 110f))
        assertEquals(100_000L, mobsterFineSeek(99_000L, 30f, 100f, 100_000L, 0f))
    }

    @Test fun onlyIntentionalFastEdgeFlingHidesMini() {
        assertEquals(1, mobsterMiniHideSide(.95f, 75f, 1200f))
        assertEquals(-1, mobsterMiniHideSide(.05f, -80f, -1200f))
        assertEquals(0, mobsterMiniHideSide(.95f, 75f, 100f))
        assertEquals(0, mobsterMiniHideSide(.50f, 75f, 1200f))
    }
}
