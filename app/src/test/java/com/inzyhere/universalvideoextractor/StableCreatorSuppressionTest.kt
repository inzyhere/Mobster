package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class StableCreatorSuppressionTest {
    @Test fun providerIdentifiersRetainCaseAndSurviveRename() {
        val key = stableCreatorFilterKey("YouTube", "UCaB")
        assertEquals("youtube:@id:55436142", key)
        assertNotEquals(key, stableCreatorFilterKey("YouTube", "UCab"))
        val hidden = setOf(requireNotNull(key))
        assertTrue(isCreatorSuppressed(hidden, "youtu.be", "Renamed creator", "UCaB"))
        assertFalse(isCreatorSuppressed(hidden, "youtube", "Renamed creator", "UCab"))
        assertFalse(isCreatorSuppressed(hidden, "vimeo", "Renamed creator", "UCaB"))
    }

    @Test fun legacyNamesAndMissingIdentifiersRemainSupported() {
        assertNull(stableCreatorFilterKey("youtube", ""))
        assertNull(stableCreatorFilterKey("youtube", "a".repeat(99)))
        assertTrue(isCreatorSuppressed(setOf("youtube:old name"), "YouTube", "Old Name", "UCaB"))
    }
}
