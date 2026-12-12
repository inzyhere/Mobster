package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterProviderBatchTest {
    private val api = MobsterProviderFeedApi
    private val session = "00000000-0000-4000-8000-000000000001"
    private val home = MobsterProviderFeedApi.Lane(MobsterProviderFeedApi.Source.HOME_VIDEO,"Film")
    private val music = MobsterProviderFeedApi.Lane(MobsterProviderFeedApi.Source.OPEN_MUSIC,"Straße Jazz")
    private fun row(lane: MobsterProviderFeedApi.Lane, status: String, cursor: String?, sessionId: String?) =
        JSONObject().put("key",lane.source.provider + ":" + lane.source.surface)
            .put("provider",lane.source.provider).put("surface",lane.source.surface)
            .put("q",lane.query).put("status",status).put("hasMore",true)
            .put("items",JSONArray()).put("retryAfterSeconds",20)
            .put("continuation",JSONObject().put("provider",lane.source.provider)
                .put("surface",lane.source.surface).put("q",lane.query)
                .put("cursor",cursor ?: JSONObject.NULL).put("session",sessionId ?: JSONObject.NULL))
    @Test fun partialResultPreservesIndependentPositions() {
        val payload = JSONObject().put("version",1).put("lanes",JSONArray()
            .put(row(music,"rate_limited",null,null)).put(row(home,"ok","abc",session)))
        val result = api.parseBatch(null,listOf(home,music),payload)
        assertEquals("abc",result[0].next?.cursor)
        assertTrue(result[0].next?.batch == true)
        assertEquals("rate_limited",result[1].status)
        assertNull(result[1].next)
        assertEquals(20,result[1].retryAfterSeconds)
    }
    @Test(expected = IllegalArgumentException::class)
    fun failureCannotAdvanceExistingCursor() {
        val old = MobsterProviderFeedApi.Continuation(home.source,null,home.query,"old",session,batch=true)
        val lane = home.copy(continuation=old)
        api.parseBatch(null,listOf(lane),JSONObject().put("version",1).put("lanes",JSONArray()
            .put(row(lane,"deadline","new",session))))
    }
    @Test fun fallbackOnlyForMissingOrExplicitlyDisabledBatch() {
        assertTrue(api.fallbackAllowed(AccountError(404,"","not_found")))
        assertTrue(api.fallbackAllowed(AccountError(503,"","provider_batch_disabled")))
        assertFalse(api.fallbackAllowed(AccountError(503,"","provider_batch_unavailable")))
        assertFalse(api.fallbackAllowed(AccountError(429,"","rate_limited")))
        assertFalse(api.fallbackAllowed(AccountError(401,"","unauthorized")))
    }
}
