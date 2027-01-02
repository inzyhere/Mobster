package com.inzyhere.universalvideoextractor

import android.database.sqlite.SQLiteDatabase
import androidx.room.Room
import java.io.File
import org.json.JSONObject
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

    @Test fun versionOneMetadataMigratesWithoutLosingExistingProfileOrOtherTables() = runBlocking {
        val ctx = RuntimeEnvironment.getApplication()
        val file = File(ctx.cacheDir, "metadata-migration-test.db")
        SQLiteDatabase.deleteDatabase(file)
        val schemaPath = "schemas/com.inzyhere.universalvideoextractor.data.local.MobsterMetadataDatabase/1.json"
        val schemaFile = listOf(File(schemaPath), File("app",schemaPath)).first { it.isFile }
        val previous = JSONObject(schemaFile.readText()).getJSONObject("database")
        SQLiteDatabase.openOrCreateDatabase(file,null).use { raw ->
            val entities=previous.getJSONArray("entities")
            for (i in 0 until entities.length()) {
                val entity=entities.getJSONObject(i)
                val table=entity.getString("tableName")
                raw.execSQL(entity.getString("createSql").replace("\${TABLE_NAME}",table))
                val indexes=entity.optJSONArray("indices")
                if(indexes!=null) for(j in 0 until indexes.length())
                    raw.execSQL(indexes.getJSONObject(j).getString("createSql").replace("\${TABLE_NAME}",table))
            }
            val queries=previous.getJSONArray("setupQueries")
            for(i in 0 until queries.length()) raw.execSQL(queries.getString(i))
            raw.execSQL("INSERT INTO own_profile_header(scope, displayName, username, bio, writtenAt) VALUES ('scope','Owner','owner','bio',1)")
            raw.execSQL("INSERT INTO notice_checkpoints(scope, writtenAt) VALUES ('scope',1)")
            raw.version=1
        }
        val db=Room.databaseBuilder(ctx,MobsterMetadataDatabase::class.java,file.absolutePath)
            .addMigrations(MobsterOwnProfileDatabase.ADD_VALIDATOR,com.inzyhere.universalvideoextractor.data.local.ADD_STORY_TRAY).build()
        try {
            val cached=requireNotNull(db.ownProfile().header("scope"))
            assertEquals("Owner",cached.displayName)
            assertNull(cached.validator)
            assertNotNull(db.notices().checkpoint("scope"))
            val etag="\""+"a".repeat(64)+"\""
            db.ownProfile().saveHeader(cached.copy(validator=etag))
            assertEquals(etag,db.ownProfile().header("scope")?.validator)
        } finally { db.close(); SQLiteDatabase.deleteDatabase(file) }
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
