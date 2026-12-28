package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MobsterProfileJpegTest {
    private fun bytes(vararg values: Int) = ByteArray(values.size) { values[it].toByte() }

    @Test fun stripsIccExifAndCommentWhilePreservingImageScan() {
        val soi = bytes(255, 216)
        val app0 = bytes(255, 224, 0, 4, 74, 70)
        val app1 = bytes(255, 225, 0, 5, 1, 2, 3)
        val app2 = bytes(255, 226, 0, 5, 4, 5, 6)
        val comment = bytes(255, 254, 0, 4, 7, 8)
        val structure = bytes(255, 219, 0, 4, 1, 2)
        val scan = bytes(255, 218, 0, 3, 3, 12, 255, 0, 14, 255, 217)
        assertArrayEquals(soi + app0 + structure + scan,
            MobsterProfileJpeg.stripMetadata(soi + app0 + app1 + app2 + comment + structure + scan))
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsTruncatedMarker() {
        MobsterProfileJpeg.stripMetadata(bytes(255,216,255,226,127,127,1,255,217))
    }

    @Test fun onlyExplicitReplayedTerminalStateRenews() {
        assertTrue(MobsterAvatarPublication.canRenewUpload(false, "rejected", true))
        assertTrue(MobsterAvatarPublication.canRenewUpload(false, "aborted", true))
        assertFalse(MobsterAvatarPublication.canRenewUpload(true, "rejected", true))
        assertFalse(MobsterAvatarPublication.canRenewUpload(false, "rejected", false))
        assertFalse(MobsterAvatarPublication.canRenewUpload(false, "uploading", true))
        assertFalse(MobsterAvatarPublication.canRenewUpload(false, "verified", true))
    }
}
