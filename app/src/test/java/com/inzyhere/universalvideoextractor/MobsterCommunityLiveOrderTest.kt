package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Test

class MobsterCommunityLiveOrderTest {
    @Test fun mixesIndependentRankedLanes() {
        assertEquals(listOf("n1","e1","n2","e2","e3"),
            mergeCommunityLiveOrder(emptyList(),listOf("n1","n2"),listOf("e1","e2","e3")))
    }
    @Test fun preservesVisiblePrefixWhenNextPageArrives() {
        assertEquals(listOf("e1","e2","n1","e3"),
            mergeCommunityLiveOrder(listOf("e1","e2"),listOf("n1"),listOf("e1","e2","e3")))
    }
    @Test fun expiredRowsAndDuplicatesDisappear() {
        assertEquals(listOf("e1","n2"),
            mergeCommunityLiveOrder(listOf("n1","e1","e1"),listOf("n2","n2"),listOf("e1")))
    }
}
