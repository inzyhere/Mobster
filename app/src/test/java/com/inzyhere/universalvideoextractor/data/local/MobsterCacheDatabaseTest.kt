package com.inzyhere.universalvideoextractor.data.local

import androidx.room.Room
import androidx.room.withTransaction
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterCacheDatabaseTest {
    @Test fun normalizedEntitiesReuseMetadataButPreserveMembershipRouteAndOrder() = runBlocking {
        val db = Room.inMemoryDatabaseBuilder(RuntimeEnvironment.getApplication(),MobsterCacheDatabase::class.java).build()
        try {
            val dao = db.feed()
            db.withTransaction {
                dao.upsertEntities(listOf(
                    FeedEntity("a","video:1","https://example.invalid/watch","Title","creator","Provider","",10,10,20),
                    FeedEntity("a","video:2","https://example.invalid/second","Second","creator","Provider","",8,10,20),
                    FeedEntity("b","video:1","private-other","Other","creator","Provider","",10,10,20)
                ))
                dao.upsertMembership(listOf(
                    FeedMembership("a","home","video:2",0,"https://example.invalid/second"),
                    FeedMembership("a","home","video:1",1,"https://example.invalid/watch"),
                    FeedMembership("a","shorts","video:1",0,"https://example.invalid/short"),
                    FeedMembership("b","home","video:1",0,"private-other")
                ))
                dao.upsertCheckpoint(FeedCheckpoint("a","home","video:1",12,5,12345))
            }
            assertEquals(listOf("video:2","video:1"),dao.rows("a","home").map { it.identity })
            assertEquals("https://example.invalid/short",dao.rows("a","shorts").single().reference)
            assertEquals("Title",dao.rows("a","shorts").single().title)
            assertEquals(12,dao.checkpoint("a","home")!!.offset)
            db.withTransaction {
                dao.purgeOtherMembership("a");dao.purgeOtherCheckpoints("a");dao.purgeOtherEntities("a")
                dao.removeMembership("a","home");dao.removeCheckpoint("a","home");dao.pruneOrphans("a")
            }
            assertTrue(dao.rows("b","home").isEmpty())
            assertEquals(listOf("video:1"),dao.existing("a",listOf("video:1","video:2")).map { it.identity })
        } finally {db.close()}
    }
}
