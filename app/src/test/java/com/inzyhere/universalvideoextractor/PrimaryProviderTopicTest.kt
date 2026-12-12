package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class PrimaryProviderTopicTest {
    @Test fun selectedCategoryWins() {
        assertEquals("sports videos",PrimaryProviderTopic.choose("home","Sports videos",
            JSONObject().put("gaming",10),0))
    }
    @Test fun arbitraryHistoryNeverLeavesDevice() {
        val value=PrimaryProviderTopic.choose("home","private personal query",JSONObject().put("private title",100),0)
        assertEquals("gaming videos",value)
    }
    @Test fun musicAndLiveStayInTheirSurface() {
        assertEquals("jazz music",PrimaryProviderTopic.choose("music","",JSONObject().put("jazz",8),0))
        assertEquals("technology live streams",PrimaryProviderTopic.choose("live","",JSONObject().put("technology",8),0))
    }
}
