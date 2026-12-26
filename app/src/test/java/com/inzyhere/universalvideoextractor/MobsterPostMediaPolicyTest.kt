package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterPostMediaPolicyTest {
    @Test fun supportsTextOneVideoOneAudioAndImageCarousel() {
        for (kinds in listOf(emptyList(), listOf("video"), listOf("audio"), List(10) { "image" })) {
            assertTrue(MobsterPostMediaPolicy.permits(kinds))
            MobsterPostMediaPolicy.validateSubmission("Caption", kinds, kinds.indices.map(Int::toString))
        }
        MobsterPostMediaPolicy.validateSubmission("", listOf("image"), listOf("id"))
    }
    @Test fun rejectsMixedUnknownOrExcessMedia() {
        for (kinds in listOf(listOf("image","video"), listOf("audio","audio"), List(11) { "image" }, listOf("application"))) {
            assertFalse(MobsterPostMediaPolicy.permits(kinds))
        }
    }
    @Test fun rejectsEmptyTextAndDuplicateAttachmentIds() {
        assertThrows(IllegalArgumentException::class.java) {
            MobsterPostMediaPolicy.validateSubmission("  ", emptyList(), emptyList())
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobsterPostMediaPolicy.validateSubmission("", listOf("image","image"), listOf("same","same"))
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobsterPostMediaPolicy.validateSubmission("Caption", listOf("image"), emptyList())
        }
    }
}
