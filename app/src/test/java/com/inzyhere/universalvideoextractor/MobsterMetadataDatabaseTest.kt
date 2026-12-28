package com.inzyhere.universalvideoextractor

import androidx.room.Room
import androidx.room.withTransaction
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class MobsterMetadataDatabaseTest {
    @Test fun allPresentationStoresShareOneRoomDatabaseAndIsolatedTables()=runBlocking {
        val db=Room.inMemoryDatabaseBuilder(RuntimeEnvironment.getApplication(),MobsterMetadataDatabase::class.java).build()
        try {
            val feed:FeedMetadataStore=db
            val library:LibraryMetadataStore=db
            val profile:OwnProfileMetadataStore=db
            val visitor:VisitorProfileMetadataStore=db
            val notice:NoticeMetadataStore=db
            val native:NativeFeedMetadataStore=db
            val search:SearchMetadataStore=db
            val discussion:DiscussionMetadataStore=db
            for(store in listOf(feed,library,profile,visitor,notice,native,search,discussion)) assertSame(db,store.metadataRoom)
            db.withTransaction {
                feed.feed().upsertCheckpoint(FeedCheckpoint("scope","home",null,0,0,1))
                library.library().saveCheckpoint(CachedLibraryCheckpoint("scope","history",null,1,0,0))
                profile.ownProfile().saveHeader(CachedOwnProfileHeader("scope","Owner","owner","",null,null,null,null,1))
                visitor.visitorProfile().saveHeader(CachedVisitorHeader("scope","target","{}",1))
                notice.notices().checkpoint(NoticeCheckpoint("scope",1))
                native.nativeFeed().checkpoint(NativeFeedCheckpoint("scope","shorts",1))
                search.search().checkpoint(CachedSearchCheckpoint("scope","key",1))
                discussion.discussion().checkpoint(DiscussionCheckpoint("scope","post","root",1))
            }
            assertNotNull(feed.feed().checkpoint("scope","home"))
            assertNotNull(library.library().checkpoint("scope","history"))
            assertNotNull(profile.ownProfile().header("scope"))
            assertNotNull(visitor.visitorProfile().header("scope","target"))
            assertNotNull(notice.notices().checkpoint("scope"))
            assertNotNull(native.nativeFeed().checkpoint("scope","shorts"))
            assertNotNull(search.search().checkpoint("scope","key"))
            assertNotNull(discussion.discussion().checkpoint("scope","post","root"))
            search.search().clearAllRows(); search.search().clearAllCheckpoints()
            assertNull(search.search().checkpoint("scope","key"))
            assertNotNull(feed.feed().checkpoint("scope","home"))
            assertNotNull(library.library().checkpoint("scope","history"))
            assertNotNull(discussion.discussion().checkpoint("scope","post","root"))
            assertNull(profile.ownProfile().header("other"))
            assertNull(notice.notices().checkpoint("other"))
        } finally { db.close() }
    }

    @Test fun productionGettersReallyReturnSameDatabaseAndOutboxRemainsSeparate() {
        val ctx=RuntimeEnvironment.getApplication()
        val db=MobsterMetadataDatabase.get(ctx)
        assertSame(db,MobsterCacheDatabase.get(ctx))
        assertSame(db,MobsterLibraryCacheDatabase.get(ctx))
        assertSame(db,MobsterOwnProfileDatabase.get(ctx))
        assertSame(db,MobsterPublicProfileDatabase.get(ctx))
        assertSame(db,MobsterNoticeCacheDatabase.get(ctx))
        assertSame(db,MobsterNativeFeedCacheDatabase.get(ctx))
        assertSame(db,MobsterSearchCacheDatabase.get(ctx))
        assertSame(db,MobsterDiscussionCacheDatabase.get(ctx))
        assertNotSame(db,MobsterLibraryOutboxDatabase.get(ctx))
    }
}
