package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterPlayerMotionTest {
    @Test fun sourceAspectAccountsForNonSquarePixelsAndInvalidMetadata() {
        assertEquals(16f / 9f, mobsterWatchAspect(1920, 1080, 1f), .001f)
        assertEquals(9f / 16f, mobsterWatchAspect(1080, 1920, 1f), .001f)
        assertEquals(4f / 3f, mobsterWatchAspect(720, 576, 16f / 15f), .001f)
        assertEquals(16f / 9f, mobsterWatchAspect(0, 0, 1f), .001f)
        assertEquals(16f / 9f, mobsterWatchAspect(720, 576, Float.NaN), .001f)
    }

    @Test fun compactAndExpandedGeometryStayInsideWindowDuringTransition() {
        for ((w, h) in listOf(360f to 800f, 800f to 360f, 200f to 160f, 1f to 1f)) {
            val header = minOf(72f, h * .22f)
            for (aspect in listOf(9f / 16f, 4f / 3f, 16f / 9f, 21f / 9f)) {
                val g = mobsterWatchGeometry(w, h, aspect, header)
                assertTrue(g.compactWidth > 0f)
                assertEquals(aspect, g.compactWidth / g.compactHeight, .001f)
                for (p in listOf(0f, .25f, .5f, .75f, 1f)) {
                    val width = g.compactWidth + (w - g.compactWidth) * p
                    val video = g.compactHeight + (g.expandedVideoHeight - g.compactHeight) * p
                    val margin = 1f - p
                    assertTrue(width + g.compactEndMargin * margin <= w + .001f)
                    assertTrue(video + header * p + g.compactBottomMargin * margin <= h + .001f)
                    assertTrue(g.compactHeight <= g.expandedVideoHeight + .001f)
                }
            }
        }
    }


    @Test fun referenceMiniStripReservesSpaceForMetadataAndControls() {
        for ((w, h) in listOf(390f to 844f, 360f to 800f, 800f to 360f, 200f to 160f, 1f to 1f)) {
            val g = mobsterWatchGeometry(w, h, 16f / 9f, minOf(72f, h * .22f))
            val strip = mobsterWatchStripGeometry(w, h, g, 24f)
            assertEquals(w, strip.width + 2f * strip.side, .001f)
            assertTrue(strip.height <= h)
            assertTrue(strip.bottom + strip.height <= h + .001f)
            assertTrue(strip.width >= g.compactWidth)
            if (w >= 360f && h >= 360f) {
                assertTrue(strip.width - g.compactWidth >= 190f)
                assertTrue(strip.height <= 64f)
            }
        }
    }

    @Test fun providerFullscreenSnapsExpandedBeforeRotationAndClearsDrag() {
        val job = kotlinx.coroutines.Job()
        val motion = MobsterPlayerMotion(false, kotlinx.coroutines.CoroutineScope(job))
        motion.begin()
        motion.drag(100f, 500f)
        assertTrue(motion.dragging)
        motion.snapExpanded()
        assertFalse(motion.dragging)
        assertEquals(1f, motion.progress, .001f)
        assertEquals(0f, motion.downwardOverdrag, .001f)
        motion.dispose()
        job.cancel()
    }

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
