package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterImageCachePolicyTest {
    @Test fun webpNegotiationOnlyTargetsOwnRevocablePublicThumbnailEndpoint() {
        val origin = "https://api.example.test"
        val path = "/v1/media/custom-thumbnail/11111111-1111-4111-8111-111111111111"
        assertTrue(MobsterImageCachePolicy.ownedPublicThumbnail(origin + path, origin))
        for (url in listOf("https://evil.example.test" + path, origin + path + "?token=x",
            origin + path + "#fragment", "http://api.example.test" + path,
            origin + "/v1/media/private-original/social_post/x/y/image",
            origin + "/v1/media/custom-thumbnail/not-a-uuid")) {
            assertFalse(url, MobsterImageCachePolicy.ownedPublicThumbnail(url, origin))
        }
        assertFalse(MobsterImageCachePolicy.ownedPublicThumbnail(origin + path, ""))
    }
    @Test fun onlyVettedPublicArtworkMayBeCachedOnDisk() {
        assertEquals(MobsterImageCachePolicy.Policy(true,true),
            MobsterImageCachePolicy.network("https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg",false,null))
        assertEquals(MobsterImageCachePolicy.Policy(true,false),
            MobsterImageCachePolicy.network("https://public.example.test/thumbnail.jpg",false,null))
        assertNull(MobsterImageCachePolicy.network("file:///tmp/picture.jpg",false,null))
    }
    @Test fun signedPrivateAndHeaderBoundRequestsCannotUsePublicCache() {
        val signed="https://storage.example.test/bucket/private/fluxhub/immutable/asset/hash?X-Amz-Signature=secret"
        assertEquals(MobsterImageCachePolicy.Policy(false,false),MobsterImageCachePolicy.network(signed,false,null))
        assertEquals(MobsterImageCachePolicy.Policy(true,false),
            MobsterImageCachePolicy.network(signed,false,"mobster-authorized-image:"+"a".repeat(64)))
        assertEquals(MobsterImageCachePolicy.Policy(false,false),
            MobsterImageCachePolicy.network("https://i.ytimg.com/thumb.jpg",true,null))
        assertEquals(MobsterImageCachePolicy.Policy(false,false),
            MobsterImageCachePolicy.network("https://example.test/photo?token=secret",false,null))
    }
    @Test fun speculativeArtworkNeverFetchesNonReusablePrivateOrCredentialUrls() {
        assertTrue(MobsterArtworkBudget.allowedUrl("https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg"))
        assertTrue(MobsterArtworkBudget.allowedUrl("https://public.example.test/thumbnail.jpg"))
        for (url in listOf("http://public.example.test/thumb.jpg", "https://example.test/private/photo.jpg",
            "https://example.test/v1/community/profile.jpg", "https://example.test/v1/media/private-original/social_post/abc/def/image",
            "https://example.test/photo.jpg?token=secret", "https://example.test/photo.jpg?%74oken=secret",
            "https://example.test/photo.jpg#anything", "https://name@example.test/photo.jpg")) {
            // Private-original paths are not reusable even if they are malformed
            // or use an origin other than the configured private gateway.
            assertFalse(url, MobsterArtworkBudget.allowedUrl(url))
        }
    }
}
