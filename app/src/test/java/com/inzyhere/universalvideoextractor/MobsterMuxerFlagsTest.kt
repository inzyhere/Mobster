package com.inzyhere.universalvideoextractor

import android.media.MediaCodec
import android.media.MediaExtractor
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterMuxerFlagsTest {
    @Test fun mapsClearSyncAndOrdinarySamples() {
        assertEquals(0, codecFlagsForExtractorSample(0))
        assertEquals(MediaCodec.BUFFER_FLAG_KEY_FRAME, codecFlagsForExtractorSample(MediaExtractor.SAMPLE_FLAG_SYNC))
    }

    @Test fun rejectsEncryptedAndPartialSamplesInsteadOfMislabelingThem() {
        for (flag in listOf(MediaExtractor.SAMPLE_FLAG_ENCRYPTED, MediaExtractor.SAMPLE_FLAG_PARTIAL_FRAME)) {
            assertTrue(runCatching { codecFlagsForExtractorSample(flag or MediaExtractor.SAMPLE_FLAG_SYNC) }.isFailure)
        }
    }
}
