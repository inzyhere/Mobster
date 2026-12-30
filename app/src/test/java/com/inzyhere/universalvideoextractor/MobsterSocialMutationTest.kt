package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterSocialMutationTest {
    private val post="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    private val comment="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    private val parent="cccccccc-cccc-4ccc-8ccc-cccccccccccc"
    @Test fun explicitFollowAndReactionOnly() {
        val follow=JSONObject().put("targetId",post).put("following",true)
        assertEquals(follow.toString(),MobsterSocialMutation.safePayload("/me/follow",follow)?.toString())
        assertNull(MobsterSocialMutation.safePayload("/me/follow",JSONObject(follow.toString()).put("following","true")))
        assertNull(MobsterSocialMutation.safePayload("/me/follow",JSONObject(follow.toString()).put("scope","another")))
        val reaction=JSONObject().put("postId",post).put("reaction","dislike")
        assertNotNull(MobsterSocialMutation.safePayload("/community/likes",reaction))
        assertNull(MobsterSocialMutation.safePayload("/community/likes",JSONObject(reaction.toString()).put("reaction","toggle")))
        assertNull(MobsterSocialMutation.safePayload("/me/block",follow))
    }

    @Test fun textRepliesMustHaveParentAndNoDeliveryGrants() {
        val reply=JSONObject().put("action","create").put("postId",post).put("commentId",comment)
            .put("body","  hello  ").put("parentId",parent)
        val cleaned=requireNotNull(MobsterSocialMutation.safePayload("/community/comments",reply))
        assertEquals("hello",cleaned.getString("body"))
        assertNull(MobsterSocialMutation.safePayload("/community/comments",JSONObject(reply.toString()).put("attachmentId",parent)))
        assertNull(MobsterSocialMutation.safePayload("/community/comments",JSONObject(reply.toString()).put("gif",JSONObject())))
        assertNull(MobsterSocialMutation.safePayload("/community/comments",JSONObject(reply.toString()).put("body","https://a.invalid/token")))
        reply.remove("parentId"); reply.put("replyToId",parent)
        assertNull(MobsterSocialMutation.safePayload("/community/comments",reply))
    }

    @Test fun receiptsMustConfirmExactExplicitState() {
        val reaction=JSONObject().put("postId",post).put("reaction","like")
        val ack=JSONObject().put("postId",post).put("liked",true).put("disliked",false).put("likeCount",2)
        assertTrue(MobsterSocialMutation.validReceipt("/community/likes",reaction,ack))
        assertFalse(MobsterSocialMutation.validReceipt("/community/likes",reaction,JSONObject(ack.toString()).put("postId",comment)))
        assertFalse(MobsterSocialMutation.validReceipt("/community/likes",reaction,JSONObject(ack.toString()).put("liked",false)))
        val create=JSONObject().put("action","create").put("commentId",comment)
        assertTrue(MobsterSocialMutation.validReceipt("/community/comments",create,JSONObject().put("commentId",comment).put("state","pending")))
        assertFalse(MobsterSocialMutation.validReceipt("/community/comments",create,JSONObject().put("commentId",comment).put("state","removed")))
    }
    @Test fun privateFollowRequestReceiptDrainsWithoutInventingApprovedFollow() {
        val request = JSONObject().put("targetId",post).put("following",true)
        val pending = JSONObject().put("targetId",post).put("following",false).put("relationshipState","requested")
        assertTrue(MobsterSocialMutation.validReceipt("/me/follow",request,pending))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",JSONObject(request.toString()).put("following",false),pending))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,JSONObject(pending.toString()).put("following",true)))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,JSONObject(pending.toString()).put("followerCount",3)))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,JSONObject(pending.toString()).put("targetId",comment)))
    }

    @Test fun oldReceiptAcknowledgesCurrentStateWithoutRepeatingIntent() {
        val request = JSONObject().put("targetId",post).put("following",true)
        val noLongerFollowing = JSONObject().put("targetId",post).put("following",false)
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,noLongerFollowing))
        val replay = JSONObject(noLongerFollowing.toString()).put("receiptReplayed",true)
        assertTrue(MobsterSocialMutation.validReceipt("/me/follow",request,replay))
        val cancel = JSONObject(request.toString()).put("following",false)
        assertTrue(MobsterSocialMutation.validReceipt("/me/follow",cancel,JSONObject(replay.toString()).put("relationshipState","requested")))
        assertTrue(MobsterSocialMutation.validReceipt("/me/follow",cancel,JSONObject(replay.toString()).put("following",true)))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,JSONObject(replay.toString()).put("receiptReplayed","true")))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,JSONObject(replay.toString()).put("followerCount",99)))
        assertFalse(MobsterSocialMutation.validReceipt("/me/follow",request,JSONObject(replay.toString()).put("following","false")))
    }

}
