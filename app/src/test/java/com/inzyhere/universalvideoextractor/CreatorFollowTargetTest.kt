package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class CreatorFollowTargetTest {
    @Test fun nativeIdentityNeverBecomesExternalSubscription() {
        val id="10000000-0000-4000-8000-000000000001"
        assertNull(CreatorFollowTarget.resolve("Mobster",id,"",false))
        assertEquals(CreatorFollowTarget(nativeId=id),CreatorFollowTarget.resolve("Mobster",id,"",true))
        assertNull(CreatorFollowTarget.resolve("Mobster","display name","",true))
    }

    @Test fun externalIdentityUsesProviderScopedKey() {
        val id="UC"+"a".repeat(22)
        assertEquals(CreatorFollowTarget(externalKey="youtube:"+id),
            CreatorFollowTarget.resolve("YouTube",id,"",true))
        assertNull(CreatorFollowTarget.resolve("YouTube","display name","",false))
        assertNull(CreatorFollowTarget.resolve("Local","artist","",false))
    }
}
