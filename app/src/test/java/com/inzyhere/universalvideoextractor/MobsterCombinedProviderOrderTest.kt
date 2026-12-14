package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
// JSON ordering has no SDK-specific behavior; use the suite's API 34 baseline.
@Config(sdk = [34], manifest = Config.NONE)
class MobsterCombinedProviderOrderTest {
    private val api=MobsterProviderFeedApi
    private val lane=MobsterProviderFeedApi.Lane(MobsterProviderFeedApi.Source.HOME_VIDEO,"jazz")
    private fun row(id:String)=JSONObject().put("id","peertube:"+id)
        .put("sourcePage","https://example.org/"+id)
    private val one=row("one")
    private val two=row("two")
    private val result=MobsterProviderFeedApi.LaneResult(lane,"ok",JSONArray().put(one).put(two),null,null)
    private fun ref(row:JSONObject)=JSONObject(row.toString()).put("laneKey","peertube:home")

    @Test fun preservesServerRankedOrderAndOriginalRows() {
        val ordered=api.orderedRows(listOf(result),JSONArray().put(ref(two)).put(ref(one)))
        assertSame(two,ordered[0].second)
        assertSame(one,ordered[1].second)
    }
    @Test(expected=IllegalArgumentException::class)
    fun rejectsChangedSourcePage() {
        api.orderedRows(listOf(result),JSONArray().put(ref(one).put("sourcePage","https://other.org/")))
    }
    @Test(expected=IllegalStateException::class)
    fun rejectsUnknownMergedIdentity() {
        api.orderedRows(listOf(result),JSONArray().put(ref(row("unknown"))))
    }
}
