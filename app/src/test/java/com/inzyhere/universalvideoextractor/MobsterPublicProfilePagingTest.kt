package com.inzyhere.universalvideoextractor

import androidx.paging.*
import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@OptIn(ExperimentalPagingApi::class)
@RunWith(RobolectricTestRunner::class)
class MobsterPublicProfilePagingTest {
    private val owner="11111111-1111-4111-8111-111111111111"
    private val target="22222222-2222-4222-8222-222222222222"
    private val first="33333333-3333-4333-8333-333333333333"
    private val second="44444444-4444-4444-8444-444444444444"
    private fun post(id:String)=JSONObject().put("postId",id).put("authorId",target)
        .put("postType","text").put("body","Public post").put("visibility","public")
        .put("publicationState","published").put("moderationState","approved").put("mediaUrl","https://private.invalid?token=secret")
    @Test fun onlyTargetPublicProjectionAndAssetMetadataSurvive() {
        assertNotNull(MobsterPublicProfileCache.projectMedia(target,"posts",post(first)))
        assertNull(MobsterPublicProfileCache.projectMedia(target,"posts",post(first).put("visibility","private")))
        assertNull(MobsterPublicProfileCache.projectMedia(target,"posts",post(first).put("authorId",owner)))
        val asset=JSONObject().put("assetId",second).put("mediaType","image").put("title","Photo")
            .put("url","https://private.invalid?secret=one")
        val safe=requireNotNull(MobsterPublicProfileCache.projectMedia(target,"assets",asset))
        assertEquals(second,NativePost(safe).id)
        assertFalse(safe.toString().contains("secret"))
    }
    @Test fun actualRoomRetainsOrderedRowsAndClearsBlockedTarget()=runBlocking {
        val ctx=RuntimeEnvironment.getApplication()
        val db=Room.inMemoryDatabaseBuilder(ctx,MobsterPublicProfileDatabase::class.java).build()
        try {
            var now=1000L
            val repo=MobsterPublicProfileRepository(ctx,owner,target,"posts",1,db,{now},{0},{true}) { cursor,_ ->
                JSONObject().put("items",JSONArray(listOf(post(if(cursor==null)first else second))))
                    .put("nextCursor",if(cursor==null)"2026-12-28T00:00:00+00:00|$first" else JSONObject.NULL)
            }
            repo.saveHeader(JSONObject().put("accountId",target).put("displayName","Creator").put("username","creator").put("email","private@example.invalid"))
            assertFalse(repo.readHeader().toString().contains("private@"))
            val mediator=repo.Mediator()
            val state=PagingState<Int,CachedVisitorMedia>(emptyList(),null,PagingConfig(pageSize=20),0)
            assertEquals(RemoteMediator.InitializeAction.LAUNCH_INITIAL_REFRESH,mediator.initialize())
            assertTrue(mediator.load(LoadType.REFRESH,state) is RemoteMediator.MediatorResult.Success)
            assertTrue(mediator.load(LoadType.APPEND,state) is RemoteMediator.MediatorResult.Success)
            val scope=MobsterPublicProfileCache.scope(owner)
            val rows=(db.profile().pagingSource(scope,target,"posts").load(PagingSource.LoadParams.Refresh(null,20,false)) as PagingSource.LoadResult.Page).data
            assertEquals(listOf(first,second),rows.map { it.identity })
            assertFalse(rows.any { it.metadata.contains("secret") })
            now+=MobsterPublicProfileRepository.RETAIN_MS
            assertNull(repo.readHeader())
            repo.clearTarget()
            assertEquals(0,db.profile().count(scope,target,"posts"))
        } finally { db.close() }
    }
}
