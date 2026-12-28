package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterMusicWarmSnapshotTest {
    private val rows=listOf(PlayerQueueItem("mobster-audio:aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa","Track"))
    @Test fun requiresLiveSessionAndOriginalFreshness() {
        val snapshot=MusicNavigationSnapshot(rows,null,0,cursor="cursor",verifiedAt=1000,marker="session",
            publicationRevision=1,feedbackRevision=2,remoteRevision=3)
        assertTrue(snapshot.fresh(61000,"session",1,2,3))
        assertFalse(snapshot.fresh(61001,"session",1,2,3))
        assertFalse(snapshot.fresh(999,"session",1,2,3))
        assertFalse(snapshot.fresh(2000,null,1,2,3))
        assertFalse(snapshot.fresh(2000,"other",1,2,3))
        assertFalse(snapshot.fresh(2000,"session",2,2,3))
        assertFalse(snapshot.fresh(2000,"session",1,3,3))
        assertFalse(snapshot.fresh(2000,"session",1,2,4))
    }
    @Test fun diskPreviewCannotBecomeVerifiedByNavigation() {
        assertFalse(MusicNavigationSnapshot(rows,null,0).fresh(2000,"session",1,2,3))
        assertFalse(ExternalMusicNavigationSnapshot(rows,0,"{}",true,0,1000).fresh(61001))
        assertTrue(ExternalMusicNavigationSnapshot(rows,0,"{}",true,0,1000).fresh(61000))
    }
}
