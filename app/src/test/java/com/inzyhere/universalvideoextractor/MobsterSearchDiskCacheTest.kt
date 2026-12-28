package com.inzyhere.universalvideoextractor

import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.MobsterSearchCacheDatabase
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterSearchDiskCacheTest {
    private fun row(id:String="a".repeat(64),url:String="https://youtu.be/abcdefghijk")=
        MobsterSearchSnapshot.Row(id,"Video",url,"youtube.com","https://private.invalid?secret=token","Creator",50,null)

    @Test fun realRoomStoresOnlySafePublicResultsAndNeverRenewsAppendAge()=runBlocking {
        val db=Room.inMemoryDatabaseBuilder(RuntimeEnvironment.getApplication(),MobsterSearchCacheDatabase::class.java).build()
        try {
            var now=1000L
            val repo=MobsterSearchDiskRepository(RuntimeEnvironment.getApplication(),"owner","c".repeat(64),db,{now},{true})
            val payload=requireNotNull(MobsterSearchSnapshot.encode(listOf(row(),row("b".repeat(64),"https://private.invalid?token=secret")),
                {true},{it}))
            repo.save(payload,true)
            val entries=repo.read()
            assertEquals(1,entries.size)
            assertEquals("",entries.single().thumbnail)
            now+=1000
            repo.save(payload,false)
            now+=MobsterSearchDiskRepository.RETAIN_MS
            assertTrue(repo.read().isEmpty())
        } finally { db.close() }
    }
    @Test fun queriesAndAccountsRemainIsolated()=runBlocking {
        val db=Room.inMemoryDatabaseBuilder(RuntimeEnvironment.getApplication(),MobsterSearchCacheDatabase::class.java).build()
        try {
            val ctx=RuntimeEnvironment.getApplication()
            val a=MobsterSearchDiskRepository(ctx,"a","a".repeat(64),db,{1000L},{true})
            val b=MobsterSearchDiskRepository(ctx,"a","b".repeat(64),db,{1000L},{true})
            val payload=requireNotNull(MobsterSearchSnapshot.encode(listOf(row()),MobsterFeedRestore::publicPage,MobsterFeedRestore::publicArtwork))
            a.save(payload,true)
            assertTrue(b.read().isEmpty())
            assertEquals(1,a.read().size)
            val c=MobsterSearchDiskRepository(ctx,"b","a".repeat(64),db,{1000L},{true})
            assertTrue(c.read().isEmpty())
            assertTrue(a.read().isEmpty())
        } finally { db.close() }
    }
}
