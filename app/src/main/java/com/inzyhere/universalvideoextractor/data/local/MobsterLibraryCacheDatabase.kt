package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.paging.PagingSource
import androidx.room.*
import java.io.File

/** No signed video or image URL is persisted. Unknown source URLs are resolved by private entry key. */
@Entity(tableName = "library_rows", primaryKeys = ["scope", "kind", "entryKey"],
    indices = [Index(value = ["scope", "kind", "position"])])
internal data class CachedLibraryRow(val scope: String, val kind: String, val entryKey: String,
    val reference: String?, val title: String, val artwork: String, val uploader: String,
    val platform: String, val watchedAt: Long, val position: Int)

@Entity(tableName = "library_checkpoints", primaryKeys = ["scope", "kind"])
internal data class CachedLibraryCheckpoint(val scope: String, val kind: String,
    val nextCursor: String?, val writtenAt: Long, val localRevision: Long, val remoteRevision: Long)

@Dao internal interface MobsterLibraryCacheDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE) suspend fun insertRows(rows: List<CachedLibraryRow>)
    @Upsert suspend fun saveCheckpoint(row: CachedLibraryCheckpoint)
    @Query("SELECT * FROM library_rows WHERE scope=:scope AND kind=:kind ORDER BY position,entryKey")
    fun pagingSource(scope: String, kind: String): PagingSource<Int, CachedLibraryRow>
    @Query("SELECT * FROM library_checkpoints WHERE scope=:scope AND kind=:kind")
    suspend fun checkpoint(scope: String, kind: String): CachedLibraryCheckpoint?
    @Query("SELECT COUNT(*) FROM library_rows WHERE scope=:scope AND kind=:kind")
    suspend fun count(scope: String, kind: String): Int
    @Query("SELECT MAX(position) FROM library_rows WHERE scope=:scope AND kind=:kind")
    suspend fun lastPosition(scope: String, kind: String): Int?
    @Query("DELETE FROM library_rows WHERE scope=:scope AND kind=:kind")
    suspend fun clearRows(scope: String, kind: String)
    @Query("DELETE FROM library_checkpoints WHERE scope=:scope AND kind=:kind")
    suspend fun clearCheckpoint(scope: String, kind: String)
    @Query("DELETE FROM library_rows WHERE scope=:scope AND kind=:kind AND entryKey=:entryKey")
    suspend fun remove(scope: String, kind: String, entryKey: String)
    @Query("DELETE FROM library_rows WHERE scope<>:scope")
    suspend fun purgeOtherRows(scope: String)
    @Query("DELETE FROM library_checkpoints WHERE scope<>:scope")
    suspend fun purgeOtherCheckpoints(scope: String)
    @Query("DELETE FROM library_rows") suspend fun clearAllRows()
    @Query("DELETE FROM library_checkpoints") suspend fun clearAllCheckpoints()
}

@Database(entities = [CachedLibraryRow::class, CachedLibraryCheckpoint::class], version = 1, exportSchema = true)
internal abstract class MobsterLibraryCacheDatabase : RoomDatabase() {
    abstract fun library(): MobsterLibraryCacheDao
    companion object {
        @Volatile private var instance: MobsterLibraryCacheDatabase? = null
        fun get(context: Context): MobsterLibraryCacheDatabase = instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext, MobsterLibraryCacheDatabase::class.java,
                File(context.noBackupFilesDir, "mobster_private_library_cache.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { instance = it }
        }
    }
}
