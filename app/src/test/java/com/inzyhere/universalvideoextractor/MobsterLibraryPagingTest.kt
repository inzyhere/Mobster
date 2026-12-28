package com.inzyhere.universalvideoextractor

import androidx.paging.*
import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@OptIn(ExperimentalPagingApi::class)
@RunWith(RobolectricTestRunner::class)
class MobsterLibraryPagingTest {
    private val owner = "11111111-1111-4111-8111-111111111111"
    private val state = PagingState<Int, CachedLibraryRow>(emptyList(), null, PagingConfig(pageSize = 30), 0)
    private fun video(url: String, title: String = "Video") = WatchHistoryEntry(url, title, "https://private.invalid/grant?token=secret", "Creator", "Video", 1234)
    @Test fun roomMediatorRestoresOrdersAppendsAndNeverPersistsUnknownDelivery() = runBlocking {
        val context = RuntimeEnvironment.getApplication()
        val db = Room.inMemoryDatabaseBuilder(context, MobsterLibraryCacheDatabase::class.java).build()
        try {
            var now = 1000L
            val unknown = "https://private.invalid/watch?token=secret"
            val public = "https://youtu.be/abcdefghijk"
            val repo = MobsterLibraryPagingRepository(context, owner, "history", 1, db, { now }, {0L}, { true }) { cursor, _ ->
                if (cursor == null) MobsterNativeLibrary.Page(listOf(video(unknown,unknown), video(public,"Second")),"next")
                else { assertEquals("next",cursor); MobsterNativeLibrary.Page(listOf(video("https://youtu.be/ABCDEFGHIJK","Third")),null) }
            }
            val mediator = repo.Mediator()
            assertEquals(RemoteMediator.InitializeAction.LAUNCH_INITIAL_REFRESH,mediator.initialize())
            assertTrue(mediator.load(LoadType.REFRESH,state) is RemoteMediator.MediatorResult.Success)
            val scope = MobsterLibraryPagingCache.scope(owner)
            val page = db.library().pagingSource(scope,"history").load(PagingSource.LoadParams.Refresh(null,30,false)) as PagingSource.LoadResult.Page<Int, CachedLibraryRow>
            assertEquals(listOf("Video","Second"),page.data.map { it.title })
            assertNull(page.data[0].reference); assertEquals("",page.data[0].artwork)
            assertFalse(page.data[0].toString().contains("secret"))
            assertEquals(public,page.data[1].reference)
            now += 2000
            assertTrue(mediator.load(LoadType.APPEND,state) is RemoteMediator.MediatorResult.Success)
            assertEquals(3,db.library().count(scope,"history"))
            assertEquals(1000L,db.library().checkpoint(scope,"history")!!.writtenAt)
            assertNull(db.library().checkpoint(scope,"history")!!.nextCursor)
            assertEquals(RemoteMediator.InitializeAction.SKIP_INITIAL_REFRESH,mediator.initialize())
            repo.removeLocal(null)
            assertEquals(0,db.library().count(scope,"history"))
        } finally { db.close() }
    }
    @Test fun failedRefreshRetainsRowsAndSwitchPurgesPreviousOwner() = runBlocking {
        val context = RuntimeEnvironment.getApplication()
        val db = Room.inMemoryDatabaseBuilder(context, MobsterLibraryCacheDatabase::class.java).build()
        try {
            var fail = false
            val repo = MobsterLibraryPagingRepository(context, owner, "saved", 1, db, { 1000L }, {0L}, { true }) { _, _ ->
                if (fail) throw java.io.IOException("offline")
                MobsterNativeLibrary.Page(listOf(video("https://youtu.be/abcdefghijk")),null)
            }
            val mediator = repo.Mediator()
            mediator.initialize(); mediator.load(LoadType.REFRESH,state)
            fail = true
            assertTrue(mediator.load(LoadType.REFRESH,state) is RemoteMediator.MediatorResult.Error)
            assertEquals(1,db.library().count(MobsterLibraryPagingCache.scope(owner),"saved"))
            val other = MobsterLibraryPagingRepository(context, "22222222-2222-4222-8222-222222222222","saved",2,db,{1000L},{0L},{true}) { _, _ ->
                MobsterNativeLibrary.Page(emptyList(),null)
            }
            other.Mediator().initialize()
            assertEquals(0,db.library().count(MobsterLibraryPagingCache.scope(owner),"saved"))
        } finally { db.close() }
    }
}
