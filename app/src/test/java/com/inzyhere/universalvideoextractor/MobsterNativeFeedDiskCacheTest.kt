package com.inzyhere.universalvideoextractor

import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.MobsterNativeFeedCacheDatabase
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterNativeFeedDiskCacheTest {
    private val owner="11111111-1111-4111-8111-111111111111"
    private val creator="22222222-2222-4222-8222-222222222222"
    private val one="33333333-3333-4333-8333-333333333333"
    private val two="44444444-4444-4444-8444-444444444444"
    private val asset="55555555-5555-4555-8555-555555555555"
    private fun post(id:String,kind:String="video")=NativePost(JSONObject().put("postId",id)
        .put("contentId",id).put("creatorId",creator).put("sourceType","social_post")
        .put("mediaType",kind).put("body","A post").put("isShort",kind=="video").put("durationMs",15000)
        .put("attachmentContentIds",JSONArray(listOf(asset))).put("attachmentMediaTypes",JSONArray(listOf(kind)))
        .put("mediaUrl","https://private.invalid?secret=one").put("feedSessionToken","secret-two"))
    @Test fun stripsGrantsAndRequiresEligibleLaneAndPreservesAttachmentIdentity() {
        val p=post(one)
        val safe=requireNotNull(MobsterNativeFeedDiskCache.project(p,"shorts"))
        assertFalse(safe.toString().contains("secret"))
        assertEquals(asset,NativePost(safe).pages.first().key)
        assertNull(MobsterNativeFeedDiskCache.project(p,"shorts-images"))
        assertNull(MobsterNativeFeedDiskCache.project(NativePost(JSONObject(p.row.toString()).put("visibility","private")),"home"))
        assertNull(MobsterNativeFeedDiskCache.project(NativePost(JSONObject(p.row.toString()).put("notInterested",true)),"home"))
    }
    @Test fun actualRoomRestoresOrderedNativeRowsAndAppendNeverRenewsAge()=runBlocking {
        val context=RuntimeEnvironment.getApplication()
        val db=Room.inMemoryDatabaseBuilder(context,MobsterNativeFeedCacheDatabase::class.java).build()
        try {
            var now=1000L
            val repo=MobsterNativeFeedRepository(context,owner,1,"shorts",db,{now},{true})
            repo.save(listOf(post(one)),false)
            now+=1000
            repo.save(listOf(post(two),post(one)),true)
            assertEquals(listOf(one,two),repo.read().map { it.id })
            val otherLane=MobsterNativeFeedRepository(context,owner,1,"home",db,{now},{true})
            assertTrue(otherLane.read().isEmpty())
            repo.save(emptyList(),false) { false }
            assertEquals(2,repo.read().size)
            now+=MobsterNativeFeedRepository.RETAIN_MS
            assertTrue(repo.read().isEmpty())
        } finally { db.close() }
    }
}
