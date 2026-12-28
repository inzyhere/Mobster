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
class MobsterOwnProfilePagingTest {
    private val owner = "11111111-1111-4111-8111-111111111111"
    private val one = "22222222-2222-4222-8222-222222222222"
    private val two = "33333333-3333-4333-8333-333333333333"
    private val next = "2026-12-28T00:00:00+00:00|$one"
    private fun row(id: String, who: String=owner) = JSONObject()
        .put("postId",id).put("authorId",who).put("postType","text").put("body","A post")
        .put("visibility","private").put("moderationState","approved").put("publicationState","published")
        .put("mediaUrl","https://private.invalid/grant?secret=one").put("feedSessionToken","secret-two")
    private val state = PagingState<Int,CachedOwnPost>(emptyList(),null,PagingConfig(pageSize=20),0)

    @Test fun projectionsNeverPersistGrantsAndRequireOwnAuthor() {
        val safe=requireNotNull(MobsterOwnProfileCache.project(owner,row(one)))
        assertEquals("private",safe.getString("visibility"))
        assertFalse(safe.toString().contains("secret"))
        assertNull(MobsterOwnProfileCache.project(owner,row(one,two)))
        assertNull(MobsterOwnProfileCache.project(owner,row(one).put("postType","unknown")))
        assertEquals(next,MobsterOwnProfileCache.validCursor(next))
        assertNull(MobsterOwnProfileCache.validCursor("https://private.invalid/token"))
    }

    @Test fun roomMediatorRefreshAppendAndFailureRetainCachedRows() = runBlocking {
        val context=RuntimeEnvironment.getApplication()
        val db=Room.inMemoryDatabaseBuilder(context,MobsterOwnProfileDatabase::class.java).build()
        try {
            var now=1000L
            var fail=false
            var revision=0L
            val repo=MobsterOwnProfileRepository(context,owner,1,db,{now},{revision},{0L},{true}) { cursor,_ ->
                if(fail) throw java.io.IOException("offline")
                JSONObject().put("items",JSONArray(listOf(row(if(cursor==null)one else two))))
                    .put("nextCursor",if(cursor==null)next else JSONObject.NULL)
            }
            val mediator=repo.Mediator()
            assertEquals(RemoteMediator.InitializeAction.LAUNCH_INITIAL_REFRESH,mediator.initialize())
            assertTrue(mediator.load(LoadType.REFRESH,state) is RemoteMediator.MediatorResult.Success)
            assertTrue(mediator.load(LoadType.APPEND,state) is RemoteMediator.MediatorResult.Success)
            val scope=MobsterOwnProfileCache.scope(owner)
            val page=db.profile().pagingSource(scope).load(PagingSource.LoadParams.Refresh(null,20,false))
            val rows=(page as PagingSource.LoadResult.Page).data
            assertEquals(listOf(one,two),rows.map { it.postId })
            assertFalse(rows.any { it.metadata.contains("secret") })
            assertEquals(RemoteMediator.InitializeAction.SKIP_INITIAL_REFRESH,mediator.initialize())
            now+=MobsterOwnProfileRepository.FRESH_MS+1; revision++; fail=true
            assertEquals(RemoteMediator.InitializeAction.LAUNCH_INITIAL_REFRESH,mediator.initialize())
            assertTrue(mediator.load(LoadType.REFRESH,state) is RemoteMediator.MediatorResult.Error)
            assertEquals(2,db.profile().count(scope))
        } finally { db.close() }
    }

    @Test fun persistentHeaderIsScopedAndExpiresWithoutCredentials() = runBlocking {
        val context=RuntimeEnvironment.getApplication()
        val db=Room.inMemoryDatabaseBuilder(context,MobsterOwnProfileDatabase::class.java).build()
        try {
            var now=1000L
            val repo=MobsterOwnProfileRepository(context,owner,1,db,{now},active={true})
            repo.saveHeader(JSONObject().put("displayName","User").put("username","user")
                .put("email","private@example.invalid").put("refreshToken","secret")
                .put("_etag","\""+"a".repeat(64)+"\""))
            val result=requireNotNull(repo.readHeader())
            assertEquals("User",result.getString("displayName"))
            assertFalse(result.toString().contains("private@"))
            assertFalse(result.toString().contains("secret"))
            assertEquals("\""+"a".repeat(64)+"\"",result.getString("_etag"))
            val another=MobsterOwnProfileRepository(context,two,1,db,{now},active={true})
            assertNull(another.readHeader())
            now+=MobsterOwnProfileRepository.RETAIN_MS
            assertNull(repo.readHeader())
        } finally { db.close() }
    }
}
