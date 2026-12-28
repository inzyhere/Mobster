package com.inzyhere.universalvideoextractor

import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.MobsterNoticeCacheDatabase
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterNoticeDiskCacheTest {
    private val owner="11111111-1111-4111-8111-111111111111"
    private val actor="22222222-2222-4222-8222-222222222222"
    private val first="33333333-3333-4333-8333-333333333333"
    private val second="44444444-4444-4444-8444-444444444444"
    private fun notice(id:String,kind:String="comment_reply")=JSONObject().put("id",id)
        .put("actorId",actor).put("actorName","Creator").put("actorUsername","creator")
        .put("kind",kind).put("createdAt","2026-12-28T00:00:00Z")
        .put("externalDiscussion",true).put("contentTitle","A title").put("commentPreview","A reply")
        .put("signedUrl","https://private.invalid/grant?secret=x")

    @Test fun onlySafeNonLivePresentationSurvives() {
        val row=requireNotNull(MobsterNoticeDiskCache.project("scope",0,notice(first)))
        val decoded=MobsterNoticeDiskCache.row(row)
        assertEquals("A reply",decoded.getString("commentPreview"))
        assertTrue(decoded.getBoolean("externalDiscussion"))
        assertFalse(decoded.toString().contains("secret"))
        assertNull(MobsterNoticeDiskCache.project("scope",0,notice(first,"creator_live")))
        assertNull(MobsterNoticeDiskCache.project("scope",0,notice(first).put("roomId",second)))
    }

    @Test fun realRoomRestoresNonLiveRowsAndPreservesOrderExpiryAndAccountScope()=runBlocking {
        val context=RuntimeEnvironment.getApplication()
        val db=Room.inMemoryDatabaseBuilder(context,MobsterNoticeCacheDatabase::class.java).build()
        try {
            var now=1000L
            val repo=MobsterNoticeRepository(context,owner,1,db,{now},{true})
            repo.save(listOf(notice(first),notice(second,"creator_live")),true)
            assertEquals(listOf(first),repo.read()!!.map { it.getString("id") })
            now+=1000
            repo.save(listOf(notice(first),notice(second)),false)
            assertEquals(listOf(first,second),repo.read()!!.map { it.getString("id") })
            repo.save(emptyList(),true) { false }
            assertEquals(2,repo.read()!!.size)
            now+=MobsterNoticeRepository.MAX_AGE
            assertNull(repo.read())
            repo.save(listOf(notice(first)),true)
            val other=MobsterNoticeRepository(context,actor,1,db,{now},{true})
            assertNull(other.read())
            assertNull(repo.read())
        } finally { db.close() }
    }
}
