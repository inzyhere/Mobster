package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class CreatorSuppressionStateTest {
    @Test fun pendingRestoreOverridesCachedCloudPreference() {
        assertEquals(setOf("youtube:b"), effectiveCreatorSuppressions(
            setOf("youtube:a", "youtube:b"), emptySet(), setOf("youtube:a")))
    }

    @Test fun pendingHideSurvivesOlderCloudSnapshot() {
        assertEquals(setOf("youtube:a", "youtube:b"), effectiveCreatorSuppressions(
            setOf("youtube:a"), setOf("youtube:b"), emptySet()))
    }

    @Test fun acknowledgedHideIsNotRecreatedAfterRemoteRestore() {
        assertEquals(emptySet<String>(), effectiveCreatorSuppressions(
            emptySet(), emptySet(), emptySet()))
    }
}
