package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class QualifiedWatchEvidenceTest {
    private fun event(type:String,value:Long=0,duration:Long=0)=JSONObject()
        .put("type",type).put("value",value).put("duration",duration)
    @Test fun startsAndTinyProgressDoNotCount() {
        assertFalse(qualifiedWatchEvidence(event("watch_start")))
        assertFalse(qualifiedWatchEvidence(event("watch_duration",1,2)))
    }
    @Test fun meaningfulWatchAndCompletionCount() {
        assertTrue(qualifiedWatchEvidence(event("watch_duration",20,100)))
        assertTrue(qualifiedWatchEvidence(event("watch_duration",8,12)))
        assertTrue(qualifiedWatchEvidence(event("watch_complete")))
    }
}
