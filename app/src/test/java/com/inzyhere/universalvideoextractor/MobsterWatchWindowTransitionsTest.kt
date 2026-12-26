package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterWatchWindowTransitionsTest {
    @Test fun exitAndMinimizeStayPortraitWithoutRecapturingLandscape() {
        val state = MobsterWatchWindowTransitions()
        assertEquals(MobsterWatchWindowMode.PORTRAIT, state.update(false))
        assertEquals(MobsterWatchWindowMode.FULLSCREEN, state.update(true))
        assertNull(state.update(true))
        assertEquals(MobsterWatchWindowMode.PORTRAIT, state.update(false))
        assertNull(state.update(false))
        assertEquals(MobsterWatchWindowMode.FULLSCREEN, state.update(true))
        assertEquals(MobsterWatchWindowMode.PORTRAIT, state.update(false))
    }

    @Test fun closingReleasesOnceAndNewHostStartsClean() {
        val state = MobsterWatchWindowTransitions()
        assertEquals(MobsterWatchWindowMode.FULLSCREEN, state.update(true))
        assertTrue(state.reset())
        assertFalse(state.reset())
        assertNull(state.mode)
        assertEquals(MobsterWatchWindowMode.PORTRAIT, state.update(false))
    }
}
