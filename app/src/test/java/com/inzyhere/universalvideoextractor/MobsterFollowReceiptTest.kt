package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterFollowReceiptTest {
    @Test fun authoritativeCountDoesNotDoubleIncrementOnReplay() {
        val old = JSONObject().put("following", false).put("followerCount", 2).put("_etag", "old")
        val receipt = JSONObject().put("following", true).put("followerCount", 3)
        val first = mobsterMergeFollowReceipt(old, receipt)
        val replay = mobsterMergeFollowReceipt(first, receipt)
        assertEquals(3L, replay.getLong("followerCount"))
        assertTrue(replay.getBoolean("following"))
        assertFalse(replay.has("_etag"))
        assertEquals(2L, old.getLong("followerCount"))
    }
    @Test fun privateFollowRequestAndCancellationAreNotFollowed() {
        val old = JSONObject().put("following",false).put("followerCount",3)
        val pending = mobsterMergeFollowReceipt(old,JSONObject().put("following",false).put("relationshipState","requested"))
        assertEquals("requested",pending.getString("relationshipState"))
        assertFalse(pending.getBoolean("following"))
        assertFalse(pending.has("followerCount"))
        val cancelled = mobsterMergeFollowReceipt(pending,JSONObject().put("following",false))
        assertFalse(cancelled.has("relationshipState"))
    }
    @Test fun legacyReceiptDoesNotInventCount() {
        val old = JSONObject().put("following", true).put("followerCount", 3)
        val next = mobsterMergeFollowReceipt(old, JSONObject().put("following", false))
        assertEquals(3L, next.getLong("followerCount"))
        assertFalse(next.getBoolean("following"))
    }
    @Test fun replayDoesNotKeepPriorCountAfterRevocation() {
        val old = JSONObject().put("following",true).put("followerCount",9).put("_etag","old")
        val current = JSONObject().put("following",false).put("receiptReplayed",true)
        val merged = mobsterMergeFollowReceipt(old,current)
        assertFalse(merged.getBoolean("following"))
        assertFalse(merged.has("followerCount"))
        assertFalse(merged.has("_etag"))
        assertEquals(9L, old.getLong("followerCount"))
    }

}
