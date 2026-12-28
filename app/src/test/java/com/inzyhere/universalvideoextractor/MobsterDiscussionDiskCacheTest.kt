package com.inzyhere.universalvideoextractor

import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.MobsterDiscussionCacheDatabase
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterDiscussionDiskCacheTest {
    private val owner="11111111-1111-4111-8111-111111111111"
    private val post="22222222-2222-4222-8222-222222222222"
    private fun comment(id:String,state:String="approved")=JSONObject().put("commentId",id)
        .put("authorId","author").put("state",state).put("body","Public comment")
        .put("likeCount",2).put("replyCount",1).put("liked",true)
        .put("attachment",JSONObject().put("assetId","image").put("url","https://private.invalid?token=secret"))
        .put("gif",JSONObject().put("provider","klipy").put("id","abc").put("url","secret"))

    @Test fun approvedTextOnlyAndNoPendingOrMediaReferences() {
        val rows=MobsterDiscussionDiskCache.project(listOf(comment("one"),comment("two","pending")))
        assertEquals(listOf("one"),rows.map { it.getString("commentId") })
        assertFalse(rows.single().has("attachment"))
        assertFalse(rows.single().has("gif"))
        assertFalse(rows.single().toString().contains("secret"))
    }

    @Test fun roomRestoresRootAndReplySeparatelyAndInvalidationClearsBoth()=runBlocking {
        val ctx=RuntimeEnvironment.getApplication()
        val db=Room.inMemoryDatabaseBuilder(ctx,MobsterDiscussionCacheDatabase::class.java).build()
        try {
            var now=1000L
            val repo=MobsterDiscussionRepository(ctx,owner,1,post,db,{now},{true})
            repo.save(null,listOf(comment("root")),true)
            repo.save("root",listOf(comment("reply")),true)
            assertEquals("root",repo.read(null)!!.single().getString("commentId"))
            assertEquals("reply",repo.read("root")!!.single().getString("commentId"))
            repo.save(null,emptyList(),true){false}
            assertEquals(1,repo.read(null)!!.size)
            repo.clearPost()
            assertNull(repo.read(null)); assertNull(repo.read("root"))
            repo.save(null,listOf(comment("root")),true)
            now+=MobsterDiscussionRepository.RETAIN_MS
            assertNull(repo.read(null))
        } finally { db.close() }
    }
}
