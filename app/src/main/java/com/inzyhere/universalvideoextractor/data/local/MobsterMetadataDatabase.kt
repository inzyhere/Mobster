package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import java.io.File
import kotlinx.coroutines.*

/** Production metadata uses one private Room database and WAL.
 * Existing narrow database types remain only for isolated tests. The durable
 * mutation outbox deliberately stays in its own database and is never retired. */
internal interface MetadataStore { val metadataRoom: RoomDatabase }
internal interface FeedMetadataStore:MetadataStore { fun feed():MobsterFeedCacheDao }
internal interface LibraryMetadataStore:MetadataStore { fun library():MobsterLibraryCacheDao }
internal interface OwnProfileMetadataStore:MetadataStore { fun ownProfile():MobsterOwnProfileDao }
internal interface NoticeMetadataStore:MetadataStore { fun notices():MobsterNoticeCacheDao }
internal interface NativeFeedMetadataStore:MetadataStore { fun nativeFeed():MobsterNativeFeedCacheDao }
internal interface SearchMetadataStore:MetadataStore { fun search():MobsterSearchCacheDao }
internal interface VisitorProfileMetadataStore:MetadataStore { fun visitorProfile():MobsterPublicProfileDao }
internal interface DiscussionMetadataStore:MetadataStore { fun discussion():MobsterDiscussionCacheDao }

@Database(entities = [
        FeedEntity::class,
        FeedMembership::class,
        FeedCheckpoint::class,
        CachedLibraryRow::class,
        CachedLibraryCheckpoint::class,
        CachedOwnPost::class,
        OwnProfileCheckpoint::class,
        CachedOwnProfileHeader::class,
        CachedActivityNotice::class,
        NoticeCheckpoint::class,
        CachedNativeFeedPost::class,
        NativeFeedCheckpoint::class,
        CachedIndexedVideo::class,
        CachedSearchCheckpoint::class,
        CachedVisitorHeader::class,
        CachedVisitorMedia::class,
        VisitorProfileCheckpoint::class,
        CachedDiscussionComment::class,
        StoryTraySnapshot::class, DiscussionCheckpoint::class
    ], version=3, exportSchema=true)
internal abstract class MobsterMetadataDatabase : RoomDatabase(),
    FeedMetadataStore, LibraryMetadataStore, OwnProfileMetadataStore, NoticeMetadataStore, NativeFeedMetadataStore, SearchMetadataStore, VisitorProfileMetadataStore, DiscussionMetadataStore {
    override val metadataRoom:RoomDatabase get()=this
    abstract override fun feed():MobsterFeedCacheDao
    abstract override fun library():MobsterLibraryCacheDao
    abstract override fun ownProfile():MobsterOwnProfileDao
    abstract override fun notices():MobsterNoticeCacheDao
    abstract override fun nativeFeed():MobsterNativeFeedCacheDao
    abstract override fun search():MobsterSearchCacheDao
    abstract override fun visitorProfile():MobsterPublicProfileDao
    abstract fun stories():MobsterStoryDao
    abstract override fun discussion():MobsterDiscussionCacheDao
    companion object {
        private const val NAME="mobster_metadata_v1.db"
        @Volatile private var singleton:MobsterMetadataDatabase?=null
        private val io=CoroutineScope(SupervisorJob()+Dispatchers.IO)
        fun exists(context:Context)=File(context.noBackupFilesDir,NAME).exists()
        fun get(context:Context):MobsterMetadataDatabase=singleton ?: synchronized(this) {
            singleton ?: Room.databaseBuilder(context.applicationContext,MobsterMetadataDatabase::class.java,
                File(context.noBackupFilesDir,NAME).absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).addMigrations(MobsterOwnProfileDatabase.ADD_VALIDATOR,ADD_STORY_TRAY).build().also { db ->
                    singleton=db
                    retireDerivedDevelopmentCaches(context.applicationContext,db)
                }
        }

        // Narrow Room caches were source-only development candidates, not the
        // existing public beta. Rebuild derived metadata from authoritative
        // reads; do not delete media, offline downloads, preferences or outbox.
        private fun retireDerivedDevelopmentCaches(context:Context,db:MobsterMetadataDatabase) {
            io.launch {
                runCatching {
                    db.openHelper.writableDatabase
                    val old=listOf("mobster_private_library_cache.db","mobster_own_profile_cache.db",
                        "mobster_notice_cache.db","mobster_native_feed_metadata.db","mobster_indexed_search_cache.db",
                        "mobster_public_profile_cache.db","mobster_discussion_cache.db")
                        .map { File(context.noBackupFilesDir,it) } + context.getDatabasePath("mobster_local_feed_cache.db")
                    old.filter { it.exists() }.forEach { android.database.sqlite.SQLiteDatabase.deleteDatabase(it) }
                }
            }
        }
    }
}
