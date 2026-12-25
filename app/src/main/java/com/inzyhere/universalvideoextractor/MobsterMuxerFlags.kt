package com.inzyhere.universalvideoextractor

import android.media.MediaCodec
import android.media.MediaExtractor

/** Extractor flags and codec buffer flags have different meanings for encryption and partial frames. */
internal fun codecFlagsForExtractorSample(sampleFlags: Int): Int {
    check((sampleFlags and MediaExtractor.SAMPLE_FLAG_ENCRYPTED) == 0) { "Encrypted samples cannot be remuxed." }
    check((sampleFlags and MediaExtractor.SAMPLE_FLAG_PARTIAL_FRAME) == 0) {
        "Partial samples require frame reassembly before remuxing."
    }
    return if ((sampleFlags and MediaExtractor.SAMPLE_FLAG_SYNC) != 0) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
}
