package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class ExternalSwipeLiveTest {
    private fun row(status:String,live:Boolean)=JSONObject()
        .put("id","abcdefghijk").put("url","https://www.youtube.com/watch?v=abcdefghijk")
        .put("platform","YouTube").put("title","Live event").put("is_live",live).put("live_status",status)
    private fun parse(vararg rows:JSONObject)=parseExternalSwipeLive(
        JSONObject().put("videos",JSONArray(rows.toList())),100L)
    @Test fun acceptsCurrentLiveWithoutTreatingAsClip() {
        val item=parse(row("is_live",true)).single()
        assertFalse(item.isClip)
        assertEquals("live",item.mediaType)
        assertNotNull(item.externalLive)
        assertEquals(100L,item.liveObservedAt)
    }
    @Test fun rejectsUpcomingEndedAndNonLive() {
        assertTrue(parse(row("is_upcoming",true),row("was_live",true),row("not_live",false)).isEmpty())
    }
    @Test fun rejectsNonHttpsAndUnsupportedSources() {
        assertTrue(parse(row("is_live",true).put("url","http://www.youtube.com/watch?v=abcdefghijk"),
            row("is_live",true).put("platform","Other")).isEmpty())
    }
}
