package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterNativeFeedRequestTest {
    @Test fun onlyReadRequestsToNativeFeedSurfacesQualify() {
        assertTrue(nativeMetadataFeedRequest("GET", "/feed?surface=home&limit=6"))
        assertTrue(nativeMetadataFeedRequest("GET", "/feed?limit=6&surface=shorts&cursor=abc"))
        listOf("/feed", "/feed?surface=music", "/feed?surface=live", "/feed?surface=home&surface=music", "/feeds?surface=home", "/feed?cursor=surface=home").forEach {
            assertFalse(it, nativeMetadataFeedRequest("GET", it))
        }
        assertFalse(nativeMetadataFeedRequest("POST", "/feed?surface=home"))
    }
}
