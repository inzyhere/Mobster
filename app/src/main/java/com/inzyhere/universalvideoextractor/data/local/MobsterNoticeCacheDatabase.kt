package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.*
import java.io.File

/** Account-scoped notification presentation only; no live room or delivery grant. */
@Entity(tableName = "notice_cache", primaryKeys = ["scope", "noticeId"],
    indices = [Index(value = ["scope", "position"])])
internal data class CachedActivityNotice(val scope: String, val noticeId: String, val position: Int,
    val displayName: String, val username: String, val actorId: String, val kind: String,
    val createdAt: String, val read: Boolean, val postId: String?, val commentId: String?, val avatarId: String?,
    val contentTitle: String?, val commentPreview: String?, val externalDiscussion: Boolean)

@Entity(tableName = "notice_checkpoints")
internal data class NoticeCheckpoint(@PrimaryKey val scope: String, val writtenAt: Long)

@Dao internal interface MobsterNoticeCacheDao {
    @Insert(onConflict = OnConflictStrategy.REPLACE) suspend fun insert(rows: List<CachedActivityNotice>)
    @Upsert suspend fun checkpoint(row: NoticeCheckpoint)
    @Query("SELECT * FROM notice_cache WHERE scope=:scope ORDER BY position,noticeId")
    suspend fun rows(scope: String): List<CachedActivityNotice>
    @Query("SELECT * FROM notice_checkpoints WHERE scope=:scope") suspend fun checkpoint(scope: String): NoticeCheckpoint?
    @Query("DELETE FROM notice_cache WHERE scope=:scope") suspend fun clear(scope: String)
    @Query("DELETE FROM notice_checkpoints WHERE scope=:scope") suspend fun clearCheckpoint(scope: String)
    @Query("DELETE FROM notice_cache WHERE scope<>:scope") suspend fun purgeOtherRows(scope: String)
    @Query("DELETE FROM notice_checkpoints WHERE scope<>:scope") suspend fun purgeOtherCheckpoints(scope: String)
    @Query("DELETE FROM notice_cache") suspend fun clearAllRows()
    @Query("DELETE FROM notice_checkpoints") suspend fun clearAllCheckpoints()
}

@Database(entities=[CachedActivityNotice::class,NoticeCheckpoint::class],version=1,exportSchema=true)
internal abstract class MobsterNoticeCacheDatabase : RoomDatabase() {
    abstract fun notices(): MobsterNoticeCacheDao
    companion object {
        @Volatile private var singleton: MobsterNoticeCacheDatabase? = null
        fun get(context: Context): MobsterNoticeCacheDatabase = singleton ?: synchronized(this) {
            singleton ?: Room.databaseBuilder(context.applicationContext,MobsterNoticeCacheDatabase::class.java,
                File(context.noBackupFilesDir,"mobster_notice_cache.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { singleton=it }
        }
    }
}
