package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterDiscussionSnapshotTest {
    private fun row() = JSONObject().put("commentId", "comment-1").put("authorId", "actor-1")
        .put("state", "approved").put("body", "hello").put("username", "user").put("liked",true)
        .put("likeCount", 3).put("replyCount", 2).put("pendingReplyCount", 1)
    @Test fun safeProjectionPreservesTextAndOnlyAuthorizedMediaIdentifiers() {
        val source = row().put("attachment", JSONObject().put("assetId", "asset-1").put("mimeType","image/gif")
            .put("source", "comment_gallery").put("url", "https://private.invalid/grant"))
            .put("gif", JSONObject().put("provider","klipy").put("id","gif_1").put("deliveryUrl","secret"))
            .put("token","secret")
        val encoded = MobsterDiscussionSnapshot.encode(listOf(source), "next")!!
        assertFalse(encoded.contains("https://")); assertFalse(encoded.contains("secret"))
        val page = MobsterDiscussionSnapshot.decode(encoded)!!
        assertEquals("next", page.cursor)
        assertEquals("hello", page.rows.single().getString("body"))
        assertEquals("asset-1", page.rows.single().getJSONObject("attachment").getString("assetId"))
        assertEquals("gif_1", page.rows.single().getJSONObject("gif").getString("id"))
        assertTrue(page.rows.single().getBoolean("liked"))
        assertEquals(1,page.rows.single().getInt("pendingReplyCount"))
    }
    @Test fun refusesPendingAndMalformedOrOversizeRows() {
        assertNull(MobsterDiscussionSnapshot.encode(listOf(row().put("state","pending")), null))
        assertNull(MobsterDiscussionSnapshot.encode(listOf(row().put("commentId","https://private.invalid/grant")),null))
        assertNull(MobsterDiscussionSnapshot.encode(listOf(row().put("body","x".repeat(2001))),null))
        assertNull(MobsterDiscussionSnapshot.encode(List(81){row()},null))
        assertNull(MobsterDiscussionSnapshot.encode(listOf(row()),"x".repeat(2049)))
    }
}
