package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NativeAudioRangeTest {
    @Test fun validOpenEndedRange() {
        assertEquals(1000L, NativeAudioRange.totalForResume("bytes 400-999/1000", 400, 600, 2000))
    }
    @Test fun rejectsMismatchedOffset() {
        assertNull(NativeAudioRange.totalForResume("bytes 399-999/1000", 400, 601, 2000))
    }
    @Test fun rejectsTruncatedOrUnknownRange() {
        assertNull(NativeAudioRange.totalForResume("bytes 400-800/1000", 400, 401, 2000))
        assertNull(NativeAudioRange.totalForResume("bytes 400-999/*", 400, 600, 2000))
        assertNull(NativeAudioRange.totalForResume("bytes 400-999/1000", 400, -1, 2000))
    }
    @Test fun rejectsBadLengthCapAndOverflow() {
        assertNull(NativeAudioRange.totalForResume("bytes 400-999/1000", 400, 599, 2000))
        assertNull(NativeAudioRange.totalForResume("bytes 400-999/1000", 400, 600, 900))
        assertNull(NativeAudioRange.totalForResume("bytes 400-999/9999999999999999999999", 400, 600, Long.MAX_VALUE))
    }
}
