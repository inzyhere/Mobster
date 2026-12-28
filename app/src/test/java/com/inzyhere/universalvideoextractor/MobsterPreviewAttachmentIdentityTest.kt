package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterPreviewAttachmentIdentityTest {
    private val post = "11111111-1111-4111-8111-111111111111"
    @Test fun galleryGrantMustMatchExactParentAndPosition() {
        assertTrue(communityGrantMatches(post, false, 2, post, 2))
        assertFalse(communityGrantMatches(post, false, 2, post, 0))
        assertFalse(communityGrantMatches(post, false, 0, post, null))
        assertFalse(communityGrantMatches(post, false, 2, "22222222-2222-4222-8222-222222222222", 2))
        assertFalse(communityGrantMatches(post, false, 10, post, 10))
    }

    @Test fun standaloneAssetDoesNotAcceptGalleryPosition() {
        assertTrue(communityGrantMatches(post, true, 0, post, null))
        assertFalse(communityGrantMatches(post, true, 1, post, 1))
    }
}
