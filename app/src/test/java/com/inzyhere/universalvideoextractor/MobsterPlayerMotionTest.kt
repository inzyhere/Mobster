package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterPlayerMotionTest {
    @Test fun shortDragReturnsToOrigin() {
        assertFalse(mobsterExpandedAfterDrag(0f, .20f))
        assertTrue(mobsterExpandedAfterDrag(1f, .80f))
    }

    @Test fun deliberateDragChangesAnchor() {
        assertTrue(mobsterExpandedAfterDrag(0f, .40f))
        assertFalse(mobsterExpandedAfterDrag(1f, .60f))
    }

    @Test fun fullTravelReachesOppositeAnchor() {
        assertTrue(mobsterExpandedAfterDrag(0f, 1f))
        assertFalse(mobsterExpandedAfterDrag(1f, 0f))
    }
}
