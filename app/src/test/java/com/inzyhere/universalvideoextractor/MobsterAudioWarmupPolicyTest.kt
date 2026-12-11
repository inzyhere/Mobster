package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterAudioWarmupPolicyTest {
    @Test fun onlyPredictableBufferedNearEndPlaybackWarms() {
        assertTrue(MobsterAudioWarmupPolicy.eligible(12_000, 5_000, true, false, 0, true))
        assertFalse(MobsterAudioWarmupPolicy.eligible(19_000, 10_000, true, false, 0, true))
        assertFalse(MobsterAudioWarmupPolicy.eligible(12_000, 4_999, true, false, 0, true))
        assertFalse(MobsterAudioWarmupPolicy.eligible(12_000, 5_000, false, false, 0, true))
        assertFalse(MobsterAudioWarmupPolicy.eligible(12_000, 5_000, true, true, 0, true))
        assertFalse(MobsterAudioWarmupPolicy.eligible(12_000, 5_000, true, false, 1, true))
        assertFalse(MobsterAudioWarmupPolicy.eligible(12_000, 5_000, true, false, 0, false))
    }
}
