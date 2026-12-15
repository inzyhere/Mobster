package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterPlayerMotionTest {
    @Test fun disposedMotionRejectsLateGestureCallbacks() {
        val scope = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Job())
        val motion = MobsterPlayerMotion(false, scope)
        motion.dispose()
        motion.begin()
        motion.drag(-300f, 500f)
        motion.settle(true) { throw AssertionError("Disposed animation completed") }
        motion.end(48f, onDismiss = { throw AssertionError("Disposed gesture dismissed") })
        motion.cancel()
        assertFalse(motion.dragging)
        assertEquals(0f, motion.progress, .001f)
        scope.coroutineContext[kotlinx.coroutines.Job]?.cancel()
    }

    @Test fun velocityCanReverseTheDragDecision() {
        assertTrue(mobsterExpandedAfterDrag(0f, .1f, -950f))
        assertFalse(mobsterExpandedAfterDrag(1f, .9f, 950f))
        assertFalse(mobsterExpandedAfterDrag(0f, .1f, -200f))
    }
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

    @Test fun reversingCompactOverdragConsumesDisplacementBeforeExpansion() {
        val down = mobsterDragPosition(0f, 0f, 80f, 500f)
        assertEquals(0f, down.progress, .001f)
        assertEquals(80f, down.overdragPx, .001f)
        val partial = mobsterDragPosition(down.progress, down.overdragPx, -30f, 500f)
        assertEquals(0f, partial.progress, .001f)
        assertEquals(50f, partial.overdragPx, .001f)
        val up = mobsterDragPosition(partial.progress, partial.overdragPx, -75f, 500f)
        assertEquals(.05f, up.progress, .001f)
        assertEquals(0f, up.overdragPx, .001f)
    }

    @Test fun dragClampsAtBothEndsAndIgnoresInvalidTravel() {
        val down = mobsterDragPosition(0f, 0f, 500f, 500f)
        assertEquals(100f, down.overdragPx, .001f)
        val up = mobsterDragPosition(0f, 100f, -800f, 500f)
        assertEquals(1f, up.progress, .001f)
        assertEquals(0f, up.overdragPx, .001f)
        assertEquals(MobsterDragPosition(.4f, 0f), mobsterDragPosition(.4f, 0f, 30f, 0f))
        assertEquals(MobsterDragPosition(.4f, 0f), mobsterDragPosition(.4f, 0f, Float.NaN, 500f))
    }

    @Test fun dismissalRequiresActualCompactOverdragAndDownwardIntent() {
        assertFalse(mobsterShouldDismiss(0f, .3f, 0f, 48f, 1500f))
        assertFalse(mobsterShouldDismiss(0f, 0f, 0f, 48f, 1500f))
        assertFalse(mobsterShouldDismiss(0f, 0f, 60f, 48f, -950f))
        assertFalse(mobsterShouldDismiss(1f, 0f, 60f, 48f, 1500f))
        assertTrue(mobsterShouldDismiss(0f, 0f, 60f, 48f, 0f))
        assertTrue(mobsterShouldDismiss(0f, 0f, 10f, 48f, 1500f))
    }
    @Test fun compactDismissalIsReachableAtShortTravel() {
        for (travel in listOf(96f, 140f, 500f, 1200f)) {
            val position = mobsterDragPosition(0f, 0f, travel, travel)
            val threshold = mobsterDismissDistance(travel, 1f)
            assertTrue(threshold <= position.overdragPx)
            assertTrue(mobsterShouldDismiss(0f, position.progress, position.overdragPx, threshold, 0f))
        }
    }
}
