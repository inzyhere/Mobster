package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class PlaybackIdentityGateTest {
    @Test fun inlinePlaybackYieldsToCompactOrExpandedWatchHost() {
        assertTrue(mayControlWatchSurface(false, false))
        assertFalse(mayControlWatchSurface(false, true))
        assertTrue(mayControlWatchSurface(true, false))
        assertTrue(mayControlWatchSurface(true, true))
    }

    @Test fun sameUrlDifferentEpisodeIsNotAnAttachment() {
        assertTrue(matchesActiveVideoIdentity("url", "ep1", "url", "ep1", "url", true, false, null, 1))
        assertFalse(matchesActiveVideoIdentity("url", "ep1", "url", "ep2", "url", true, false, null, 1))
    }

    @Test fun oldNativeSessionCannotControlNewSession() {
        assertTrue(matchesActiveVideoIdentity("url", null, "url", null, "url", true, true, 2, 2))
        assertFalse(matchesActiveVideoIdentity("url", null, "url", null, "url", true, true, 1, 2))
        assertFalse(matchesActiveVideoIdentity("url", null, "url", null, "url", true, true, null, 2))
    }

    @Test fun activeKeyAloneIsNotEnough() {
        assertFalse(matchesActiveVideoIdentity("url", null, "url", null, "old", true, false, null, 1))
        assertFalse(matchesActiveVideoIdentity("url", null, "url", null, null, true, false, null, 1))
        assertFalse(matchesActiveVideoIdentity("url", null, "url", null, "url", false, false, null, 1))
        assertFalse(matchesActiveVideoIdentity("", null, "", null, "", true, false, null, 1))
    }

    @Test fun publicVideoDoesNotRequireNativeSessionGeneration() {
        assertTrue(matchesActiveVideoIdentity("url", null, "url", null, "url", true, false, null, 99))
    }
}
