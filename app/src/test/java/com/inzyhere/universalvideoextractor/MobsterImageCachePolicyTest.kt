package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterImageCachePolicyTest {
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
}
