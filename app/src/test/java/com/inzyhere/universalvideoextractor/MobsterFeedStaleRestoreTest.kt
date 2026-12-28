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
class MobsterFeedStaleRestoreTest {
    private val context get() = RuntimeEnvironment.getApplication()
    private val prefs get() = context.getSharedPreferences("mobster_feed_restore_v1", Context.MODE_PRIVATE)
    private val key = "https://youtu.be/abcdefghijk"
    private val row = MobsterFeedDiskStore.Row(key, "Title", "Creator", "YouTube",
        "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg", 100, 1080, 1920)
    private fun store(owner: String = "owner", current: () -> Boolean = { true }) =
        MobsterFeedDiskStore(context, owner, null, current)

    @Test fun staleSnapshotSurvivesReadAndScrollCheckpointWithoutBecomingFresh() {
        prefs.edit().clear().commit()
        val store = store()
        store.write("home", MobsterFeedDiskStore.Snapshot(listOf(row), key, 24, 4))
        val timestamp = System.currentTimeMillis() - MobsterFeedCacheAge.FRESH_MS - 1_000
        prefs.edit().putString("home", JSONObject(prefs.getString("home", null)!!)
            .put("writtenAt", timestamp).toString()).commit()
        val snapshot = store.read("home")!!
        assertTrue(snapshot.isStale)
        assertEquals(row, snapshot.rows.single())
        assertEquals(24, snapshot.offset)
        assertTrue(prefs.contains("home"))
        store.write("home", snapshot.copy(offset = 50))
        assertEquals(timestamp, JSONObject(prefs.getString("home", null)!!).getLong("writtenAt"))
        assertEquals(50, store.read("home")!!.offset)
    }

    @Test fun hardExpiryAndAccountSwitchPurgeAndPreventOldWrites() {
        prefs.edit().clear().commit()
        var current = true
        val original = store(current = { current })
        val snapshot = MobsterFeedDiskStore.Snapshot(listOf(row), key, 0, 1)
        original.write("home", snapshot)
        prefs.edit().putString("home", JSONObject(prefs.getString("home", null)!!)
            .put("writtenAt", System.currentTimeMillis() - MobsterFeedCacheAge.PUBLIC_RETENTION_MS - 1000)
            .toString()).commit()
        assertNull(original.read("home"))
        assertFalse(prefs.contains("home"))
        original.write("home", snapshot)
        current = false
        val other = store("other")
        assertNull(other.read("home"))
        original.write("home", snapshot)
        assertNull(other.read("home"))
    }

    @Test fun emptyRefreshRetainsPreviousSafeDiscoveryPage() {
        val pagePrefs = context.getSharedPreferences("stale-page", Context.MODE_PRIVATE)
        pagePrefs.edit().clear().commit()
        val pageKey = "shorts_page_v2_0"
        val payload = JSONObject().put("ok", true).put("videos", JSONArray()
            .put(JSONObject().put("url", key).put("title", "Title")))
        MobsterDiscoveryPageCache.write(pagePrefs,pageKey,"shorts_page_",payload)
        val at=System.currentTimeMillis()-MobsterFeedCacheAge.FRESH_MS-1_000
        pagePrefs.edit().putLong(pageKey+"_at",at).commit()
        assertTrue(MobsterDiscoveryPageCache.readPage(pagePrefs,pageKey)!!.isStale)
        MobsterDiscoveryPageCache.write(pagePrefs,pageKey,"shorts_page_",JSONObject().put("ok",false))
        assertTrue(MobsterDiscoveryPageCache.readPage(pagePrefs,pageKey)!!.isStale)
        assertEquals(at,pagePrefs.getLong(pageKey+"_at",0L))
    }
}
