package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class VideoHandoffRetentionPolicyTest {
    @Test fun preservesStableIdentitiesButNotUnknownQueryCredentials() {
        assertTrue(VideoHandoffRetentionPolicy.stableIdentity("https://www.youtube.com/watch?v=abcdefghijk", true, false))
        assertTrue(VideoHandoffRetentionPolicy.stableIdentity("https://api.example.org/v1/community/media/id", false, true))
        assertTrue(VideoHandoffRetentionPolicy.stableIdentity("content://media/external/video/media/42", false, false))
        assertTrue(VideoHandoffRetentionPolicy.stableIdentity("https://example.org/video", false, false))
        assertFalse(VideoHandoffRetentionPolicy.stableIdentity("https://example.org/video?signature=temporary", false, false))
        assertFalse(VideoHandoffRetentionPolicy.stableIdentity("https://user:secret@example.org/video", false, false))
        assertFalse(VideoHandoffRetentionPolicy.stableIdentity("https://example.org/video#secret", false, false))
    }

    @Test fun duplicateOfflineOccurrencesMustNotShareRetainedQueue() {
        assertTrue(VideoHandoffRetentionPolicy.sameOccurrence(null, null, null, null))
        assertTrue(VideoHandoffRetentionPolicy.sameOccurrence("p", 2, "p", 2))
        assertFalse(VideoHandoffRetentionPolicy.sameOccurrence("p", 2, "p", 3))
        assertFalse(VideoHandoffRetentionPolicy.sameOccurrence("p", 2, null, null))
    }
}
