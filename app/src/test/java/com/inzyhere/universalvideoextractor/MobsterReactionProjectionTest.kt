package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterReactionProjectionTest {
    @Test fun pendingVoteChangesDisplayWithoutMutatingConfirmedState() {
        val confirmed = MobsterReactionProjection(false, false, 4)
        assertEquals(MobsterReactionProjection(true, false, 5), confirmed.withIntent("like"))
        assertEquals(MobsterReactionProjection(false, true, 4), confirmed.withIntent("dislike"))
        assertEquals(MobsterReactionProjection(false, false, 4), confirmed.withIntent(null))
        assertEquals(4L, requireNotNull(confirmed.count))
    }

    @Test fun changingOrRemovingVoteAppliesOnlyOneCountDelta() {
        val liked = MobsterReactionProjection(true, false, 4)
        val disliked = MobsterReactionProjection(false, true, 4)
        assertEquals(MobsterReactionProjection(false, false, 3), liked.withIntent("none"))
        assertEquals(MobsterReactionProjection(false, true, 3), liked.withIntent("dislike"))
        assertEquals(MobsterReactionProjection(true, false, 5), disliked.withIntent("like"))
        assertEquals(liked, liked.withIntent("like"))
        // A remote authoritative receipt arrives while the optimistic overlay
        // is present; matching desired state must not increment twice.
        assertEquals(5L, requireNotNull(MobsterReactionProjection(true, false, 5).withIntent("like").count))
    }

    @Test fun boundedCountsAndUnsupportedOrUnavailableFeedback() {
        assertNull(MobsterReactionProjection(false, false, null).withIntent("like").count)
        assertEquals(0L, requireNotNull(MobsterReactionProjection(true, false, 0).withIntent("none").count))
        assertEquals(Long.MAX_VALUE, requireNotNull(MobsterReactionProjection(false, false, Long.MAX_VALUE).withIntent("like").count))
        val base=MobsterReactionProjection(false,false,4)
        assertEquals(base,base.withIntent("not_interested"))
        assertEquals(base,base.withIntent("toggle"))
    }
}
