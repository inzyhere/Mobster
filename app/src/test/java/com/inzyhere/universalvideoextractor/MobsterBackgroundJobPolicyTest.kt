package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterBackgroundJobPolicyTest {
    @Test fun ownerGenerationAndAttemptFenceEveryTransfer() {
        assertTrue(MobsterBackgroundJobPolicy.mayRun("a","a",1,1,"running","x","x"))
        assertFalse(MobsterBackgroundJobPolicy.mayRun("a","b",1,1,"running","x","x"))
        assertFalse(MobsterBackgroundJobPolicy.mayRun("a","a",1,2,"running","x","x"))
        assertFalse(MobsterBackgroundJobPolicy.mayRun("a","a",1,1,"cancelled","x","x"))
        assertFalse(MobsterBackgroundJobPolicy.mayRun("a","a",1,1,"running","x","y"))
    }
    @Test fun cancelCannotBeOverwrittenByStaleWorkerButConfirmedServerPublicationWins() {
        assertFalse(MobsterBackgroundJobPolicy.mayFinish("cancelled","a","a","retrying"))
        assertFalse(MobsterBackgroundJobPolicy.mayFinish("running","a","b","published"))
        assertTrue(MobsterBackgroundJobPolicy.mayFinish("cancelled","a","a","published"))
        assertTrue(MobsterBackgroundJobPolicy.mayFinish("running","a","a","retrying"))
    }
    @Test fun storyStagingHasBoundedLifetime() {
        val t=MobsterBackgroundJobPolicy.STORY_DRAFT_TTL_MS
        assertFalse(MobsterBackgroundJobPolicy.storyDraftExpired(1, t))
        assertTrue(MobsterBackgroundJobPolicy.storyDraftExpired(1, t+1))
        assertFalse(MobsterBackgroundJobPolicy.storyDraftExpired(0, t+1))
    }
    @Test fun cancelledStoryRequiresANewDraft() {
        assertFalse(MobsterBackgroundJobPolicy.retryable("story","cancelled"))
        assertTrue(MobsterBackgroundJobPolicy.retryable("story","failed"))
        assertTrue(MobsterBackgroundJobPolicy.retryable("media","cancelled"))
        assertFalse(MobsterBackgroundJobPolicy.retryable("story","published"))
        assertTrue(MobsterBackgroundJobPolicy.confirmed("story","published",""))
    }
    @Test fun completeRequiresRealServerPublicationAndPostApproval() {
        assertFalse(MobsterBackgroundJobPolicy.confirmed("media","draft","approved"))
        assertFalse(MobsterBackgroundJobPolicy.confirmed("post","published","pending"))
        assertTrue(MobsterBackgroundJobPolicy.confirmed("post","published","approved"))
        assertTrue(MobsterBackgroundJobPolicy.confirmed("media","published","approved"))
    }
}
