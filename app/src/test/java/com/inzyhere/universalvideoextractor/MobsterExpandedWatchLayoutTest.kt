package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterExpandedWatchLayoutTest {
    @Test fun cinemaVideoDoesNotCompressPortraitControlViewport() {
        val standard = mobsterExpandedWatchHeight(360f, 800f, 16f / 9f, 0f)
        assertEquals(202.5f, standard, .001f)
        assertEquals(standard, mobsterExpandedWatchHeight(360f, 800f, 21f / 9f, 0f), .001f)
        assertEquals(standard, mobsterExpandedWatchHeight(360f, 800f, 2.39f, 0f), .001f)
    }

    @Test fun portraitAndSquareContentCanStillUseTallerViewport() {
        assertEquals(360f, mobsterExpandedWatchHeight(360f, 800f, 1f, 0f), .001f)
        assertEquals(496f, mobsterExpandedWatchHeight(360f, 800f, 9f / 16f, 0f), .001f)
    }

    @Test fun resizeRespectsShortWindowsAndHeader() {
        assertEquals(223.2f, mobsterExpandedWatchHeight(800f, 360f, 2.39f, 0f), .001f)
        assertEquals(60f, mobsterExpandedWatchHeight(200f, 160f, 2.39f, 100f), .001f)
        assertEquals(0f, mobsterExpandedWatchHeight(0f, 800f, 2.39f, 0f), .001f)
        assertEquals(202.5f, mobsterExpandedWatchHeight(360f, 800f, Float.NaN, 0f), .001f)
    }
}
