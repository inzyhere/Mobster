package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayInputStream
import java.util.concurrent.CancellationException

class MobsterCommentGalleryTest {
    @Test fun snapshotsExactlySelectedBytes() {
        val original = byteArrayOf(1, 2, 3, 4)
        assertArrayEquals(original, MobsterCommentGallery.readBounded(ByteArrayInputStream(original)))
        val maximum = ByteArray(MobsterCommentGallery.MAX_BYTES)
        assertEquals(maximum.size, MobsterCommentGallery.readBounded(ByteArrayInputStream(maximum)).size)
    }

    @Test fun rejectsEmptyAndOversizedStreams() {
        for (size in listOf(0, MobsterCommentGallery.MAX_BYTES + 1)) {
            try {
                MobsterCommentGallery.readBounded(ByteArrayInputStream(ByteArray(size)))
                fail("Expected bounded read to reject size " + size)
            } catch (_: IllegalArgumentException) { }
        }
    }

    @Test fun cancellationStopsRead() {
        try {
            MobsterCommentGallery.readBounded(ByteArrayInputStream(byteArrayOf(1))) {
                throw CancellationException("cancelled")
            }
            fail("Expected cancellation")
        } catch (_: CancellationException) { }
    }
}
