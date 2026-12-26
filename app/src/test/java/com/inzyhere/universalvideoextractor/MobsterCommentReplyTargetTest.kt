package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterCommentReplyTargetTest {
    private val root = "11111111-1111-4111-8111-111111111111"
    private val child = "22222222-2222-4222-8222-222222222222"
    private val other = "33333333-3333-4333-8333-333333333333"

    @Test fun rootReplyUsesExactCommentAndNoExtraMention() {
        val target = requireNotNull(MobsterCommentReplyTarget.select(root, null,
            "approved", "alice", "Alice", null))
        assertEquals(root, target.rootId)
        assertNull(target.childId)
        assertEquals("@alice", target.authorLabel)
        assertEquals("Hello", target.body(" Hello "))
    }

    @Test fun childReplyTargetsAuthorInsideExistingRoot() {
        val target = requireNotNull(MobsterCommentReplyTarget.select(child, root,
            "approved", "bob", "Bob", root))
        assertEquals(root, target.rootId)
        assertEquals(child, target.childId)
        assertEquals("@bob Thanks", target.body("Thanks"))
        assertEquals("@bob Thanks", target.body("@bob Thanks"))
        assertEquals("@bob", target.body("")) // attachment-only reply caption
    }

    @Test fun noReplyTargetForPendingRemovedForeignOrSelfParentedRows() {
        assertNull(MobsterCommentReplyTarget.select(root, null, "pending", "alice", null, null))
        assertNull(MobsterCommentReplyTarget.select(child, root, "removed", "bob", null, root))
        assertNull(MobsterCommentReplyTarget.select(child, root, "approved", "bob", null, other))
        assertNull(MobsterCommentReplyTarget.select(child, child, "approved", "bob", null, child))
        assertNull(MobsterCommentReplyTarget.select("invalid", null, "approved", "bob", null, null))
    }

    @Test fun nameOnlyAccountHasVisibleTargetLabel() {
        val target = requireNotNull(MobsterCommentReplyTarget.select(child, root,
            "approved", null, "Member", root))
        assertEquals("Member", target.authorLabel)
        assertEquals("Reply to Member: Hello", target.body("Hello"))
    }
}
