package com.inzyhere.universalvideoextractor

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterDiscoveryPageCacheTest {
    private fun row(url:String)=JSONObject().put("url",url).put("title","Video")
        .put("thumbnail","https://i.ytimg.com/a?secret=x").put("http_headers",JSONObject().put("Authorization","secret"))
        .put("source_url","https://example.org/private?token=x")
    @Test fun onlyPublicNonLiveMetadataAndCanonicalUniqueRowsSurvive() {
        val rows=JSONArray().put(row("https://www.youtube.com/watch?v=abcdefghijk"))
            .put(row("https://youtu.be/abcdefghijk"))
            .put(row("https://www.youtube.com/watch?v=12345678901").put("is_live",true))
            .put(row("https://example.org/video.mp4?token=x"))
        val safe=MobsterDiscoveryPageCache.safeRows(rows)
        assertEquals(1,safe.length())
        val item=safe.getJSONObject(0)
        assertFalse(item.has("http_headers"))
        assertFalse(item.has("source_url"))
        assertEquals("",item.getString("thumbnail"))
    }
    @Test fun pageWritesRemoveLegacyPayloadsAndBoundRetention() {
        val prefs=RuntimeEnvironment.getApplication().getSharedPreferences("page-cache-test",Context.MODE_PRIVATE)
        prefs.edit().clear().putString("shorts_page_0","legacy raw").putLong("shorts_page_0_at",System.currentTimeMillis()).commit()
        val input=JSONObject().put("ok",true).put("providerContinuation",JSONObject().put("secret","cursor"))
            .put("videos",JSONArray().put(row("https://youtu.be/abcdefghijk")))
        repeat(20) { MobsterDiscoveryPageCache.write(prefs,"shorts_page_v2_$it","shorts_page_",input) }
        assertFalse(prefs.contains("shorts_page_0"))
        val keys=prefs.all.keys.filter { it.startsWith("shorts_page_v2_") && !it.endsWith("_at") }
        assertEquals(8,keys.size)
        val saved=JSONObject(MobsterDiscoveryPageCache.read(prefs,keys.first())!!)
        assertFalse(saved.has("providerContinuation"))
    }
    @Test fun strongQueryKeysDoNotShareJavaHashCollisions() {
        assertNotEquals(MobsterDiscoveryPageCache.homeKey("Aa",0),MobsterDiscoveryPageCache.homeKey("BB",0))
        assertNotEquals(MobsterDiscoveryPageCache.homeKey("Aa",0),MobsterDiscoveryPageCache.homeKey("Aa",1))
    }
}
