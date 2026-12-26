package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterVideoMiniGeometryTest {
    @Test fun sizeStaysWithinInsetsForLandscapeAndPortrait() {
        listOf(16f/9f, 9f/16f).forEach { aspect ->
            listOf(false, true).forEach { large ->
                val size = mobsterVideoMiniSize(340f, 520f, aspect, large)
                assertTrue(size.width <= 340f && size.height <= 520f)
                assertEquals(aspect, size.width / size.height, .0001f)
            }
        }
    }
    @Test fun largerModeEnlargesNormalVideo() {
        val small = mobsterVideoMiniSize(360f, 620f, 16f/9f, false)
        val large = mobsterVideoMiniSize(360f, 620f, 16f/9f, true)
        assertTrue(large.width > small.width)
        assertTrue(large.height > small.height)
    }
    @Test fun dragCannotMoveOutsideBounds() {
        assertEquals(0f, mobsterMiniAnchor(.5f, -100f, 100f), 0f)
        assertEquals(1f, mobsterMiniAnchor(.5f, 100f, 100f), 0f)
        assertEquals(.5f, mobsterMiniAnchor(.5f, 50f, 0f), 0f)
        assertEquals(.75f, mobsterMiniAnchor(.5f, 25f, 100f), 0f)
    }
}
