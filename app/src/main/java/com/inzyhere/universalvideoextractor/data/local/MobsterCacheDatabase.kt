package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.paging.PagingSource
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Index
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.Upsert

/** Only validated presentation metadata, never credentials or grants. */
@Entity(tableName = "feed_entities", primaryKeys = ["scope", "identity"])
internal data class FeedEntity(
    val scope: String, val identity: String, val reference: String,
    val title: String, val creator: String, val platform: String, val artwork: String,
    val duration: Int, val width: Int, val height: Int
)

@Entity(tableName = "feed_membership", primaryKeys = ["scope", "surface", "identity"],
    indices = [Index(value = ["scope", "surface", "position"], unique = true)])
internal data class FeedMembership(val scope: String, val surface: String, val identity: String, val position: Int, val reference: String)

@Entity(tableName = "feed_checkpoints", primaryKeys = ["scope", "surface"])
internal data class FeedCheckpoint(val scope: String, val surface: String, val anchor: String?,
                                    val offset: Int, val page: Int, val writtenAt: Long)

@Dao
internal interface MobsterFeedCacheDao {
    @Upsert suspend fun upsertEntities(rows: List<FeedEntity>)
    @Upsert suspend fun upsertMembership(rows: List<FeedMembership>)
    @Upsert suspend fun upsertCheckpoint(row: FeedCheckpoint)

    @Query("SELECT * FROM feed_entities WHERE scope=:scope AND identity IN (:identities)")
    suspend fun existing(scope: String, identities: List<String>): List<FeedEntity>

    @Query("SELECT * FROM feed_checkpoints WHERE scope=:scope AND surface=:surface")
    suspend fun checkpoint(scope: String, surface: String): FeedCheckpoint?

    @Query("SELECT e.scope,e.identity,m.reference AS reference,e.title,e.creator,e.platform,e.artwork,e.duration,e.width,e.height FROM feed_membership m JOIN feed_entities e ON e.scope=m.scope AND e.identity=m.identity WHERE m.scope=:scope AND m.surface=:surface ORDER BY m.position")
    suspend fun rows(scope: String, surface: String): List<FeedEntity>

    @Query("SELECT e.scope,e.identity,m.reference AS reference,e.title,e.creator,e.platform,e.artwork,e.duration,e.width,e.height FROM feed_membership m JOIN feed_entities e ON e.scope=m.scope AND e.identity=m.identity WHERE m.scope=:scope AND m.surface=:surface ORDER BY m.position")
    fun pagingSource(scope: String, surface: String): PagingSource<Int, FeedEntity>

    @Query("DELETE FROM feed_membership WHERE scope=:scope AND surface=:surface")
    suspend fun removeMembership(scope: String, surface: String)
    @Query("DELETE FROM feed_checkpoints WHERE scope=:scope AND surface=:surface")
    suspend fun removeCheckpoint(scope: String, surface: String)
    @Query("DELETE FROM feed_entities WHERE scope=:scope AND NOT EXISTS (SELECT 1 FROM feed_membership m WHERE m.scope=feed_entities.scope AND m.identity=feed_entities.identity)")
    suspend fun pruneOrphans(scope: String)

    @Query("DELETE FROM feed_membership WHERE scope<>:scope")
    suspend fun purgeOtherMembership(scope: String)
    @Query("DELETE FROM feed_checkpoints WHERE scope<>:scope")
    suspend fun purgeOtherCheckpoints(scope: String)
    @Query("DELETE FROM feed_entities WHERE scope<>:scope")
    suspend fun purgeOtherEntities(scope: String)
}

@Database(entities = [FeedEntity::class, FeedMembership::class, FeedCheckpoint::class],
    version = 1, exportSchema = true)
internal abstract class MobsterCacheDatabase : RoomDatabase() {
    abstract fun feed(): MobsterFeedCacheDao

    companion object {
        @Volatile private var instance: MobsterCacheDatabase? = null
        fun get(context: Context): MobsterCacheDatabase = instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext, MobsterCacheDatabase::class.java,
                "mobster_local_feed_cache.db")
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING)
                .build().also { instance = it }
        }
    }
}
