package com.inzyhere.universalvideoextractor

import android.content.Context
import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.MobsterCacheDatabase
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterNormalizedFeedStoreTest {
    @Test fun migratesActualLegacySnapshotBeforeNetworkAndPreservesItsAge() = runBlocking {
        val context = RuntimeEnvironment.getApplication()
        val prefs = context.getSharedPreferences("mobster_feed_restore_v1",Context.MODE_PRIVATE)
        prefs.edit().clear().commit()
        val legacy = MobsterFeedDiskStore(context,"test-owner",null) { true }
        val video = "https://youtu.be/abcdefghijk"
        val row = MobsterFeedDiskStore.Row(video,"Title","Creator","YouTube",duration=95,width=720,height=1280)
        legacy.write("home",MobsterFeedDiskStore.Snapshot(listOf(row),video,12,3))
        val timestamp = System.currentTimeMillis()-MobsterFeedCacheAge.FRESH_MS-2_000
        prefs.edit().putString("home",JSONObject(prefs.getString("home",null)!!)
            .put("writtenAt",timestamp).toString()).commit()
        val db = Room.inMemoryDatabaseBuilder(context,MobsterCacheDatabase::class.java).build()
        try {
            val store = MobsterNormalizedFeedStore(context,"test-owner",null,{db}) { true }
            store.prepare()
            val saved = store.read("home")!!
            assertEquals(row,saved.rows.single())
            assertTrue(saved.isStale)
            assertEquals(timestamp,saved.writtenAt)
            assertEquals(12,saved.offset)
            assertFalse(prefs.contains("home"))
            val reopened = MobsterNormalizedFeedStore(context,"test-owner",null,{db}) { true }
            reopened.prepare()
            assertEquals(timestamp,reopened.read("home")!!.writtenAt)
            assertNull(reopened.read("live"))
            val other = MobsterNormalizedFeedStore(context,"other-owner",null,{db}) { true }
            other.prepare()
            assertNull(other.read("home"))
        } finally {db.close()}
    }
}
