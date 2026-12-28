package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.paging.PagingSource
import androidx.room.*
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import java.io.File

/** Account-private display metadata; no delivery URLs, credentials, or authorization tokens. */
@Entity(tableName = "own_profile_posts", primaryKeys = ["scope", "postId"],
    indices = [Index(value = ["scope", "position"])])
internal data class CachedOwnPost(val scope: String, val postId: String, val position: Int, val metadata: String)

@Entity(tableName = "own_profile_page")
internal data class OwnProfileCheckpoint(@PrimaryKey val scope: String, val nextCursor: String?,
    val writtenAt: Long, val contentRevision: Long, val publicationRevision: Long)

@Entity(tableName = "own_profile_header")
internal data class CachedOwnProfileHeader(@PrimaryKey val scope: String, val displayName: String,
    val username: String, val bio: String, val avatar: String?, val published: Long?, val followers: Long?,
    val following: Long?, val writtenAt: Long, val validator:String?=null)

@Dao internal interface MobsterOwnProfileDao {
    @Insert(onConflict = OnConflictStrategy.IGNORE) suspend fun insertPosts(rows: List<CachedOwnPost>)
    @Upsert suspend fun saveCheckpoint(row: OwnProfileCheckpoint)
    @Upsert suspend fun saveHeader(header: CachedOwnProfileHeader)
    @Query("SELECT * FROM own_profile_header WHERE scope=:scope") suspend fun header(scope: String): CachedOwnProfileHeader?
    @Query("SELECT * FROM own_profile_page WHERE scope=:scope") suspend fun checkpoint(scope: String): OwnProfileCheckpoint?
    @Query("SELECT * FROM own_profile_posts WHERE scope=:scope ORDER BY position,postId")
    fun pagingSource(scope: String): PagingSource<Int, CachedOwnPost>
    @Query("SELECT COUNT(*) FROM own_profile_posts WHERE scope=:scope") suspend fun count(scope: String): Int
    @Query("SELECT MAX(position) FROM own_profile_posts WHERE scope=:scope") suspend fun lastPosition(scope: String): Int?
    @Query("DELETE FROM own_profile_posts WHERE scope=:scope") suspend fun clearPosts(scope: String)
    @Query("DELETE FROM own_profile_page WHERE scope=:scope") suspend fun clearCheckpoint(scope: String)
    @Query("DELETE FROM own_profile_header WHERE scope=:scope") suspend fun clearHeader(scope: String)
    @Query("DELETE FROM own_profile_posts WHERE scope<>:scope") suspend fun purgeOtherPosts(scope: String)
    @Query("DELETE FROM own_profile_page WHERE scope<>:scope") suspend fun purgeOtherPages(scope: String)
    @Query("DELETE FROM own_profile_header WHERE scope<>:scope") suspend fun purgeOtherHeaders(scope: String)
    @Query("DELETE FROM own_profile_posts") suspend fun clearAllPosts()
    @Query("DELETE FROM own_profile_page") suspend fun clearAllPages()
    @Query("DELETE FROM own_profile_header") suspend fun clearAllHeaders()
}

@Database(entities = [CachedOwnPost::class, OwnProfileCheckpoint::class, CachedOwnProfileHeader::class],
    version = 2, exportSchema = true)
internal abstract class MobsterOwnProfileDatabase : RoomDatabase() {
    abstract fun profile(): MobsterOwnProfileDao
    companion object {
        val ADD_VALIDATOR=object:Migration(1,2) {
            override fun migrate(db:SupportSQLiteDatabase) {
                db.execSQL("ALTER TABLE own_profile_header ADD COLUMN validator TEXT")
            }
        }
        @Volatile private var instance: MobsterOwnProfileDatabase? = null
        fun get(context: Context): MobsterOwnProfileDatabase = instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext, MobsterOwnProfileDatabase::class.java,
                File(context.noBackupFilesDir, "mobster_own_profile_cache.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).addMigrations(ADD_VALIDATOR).build().also { instance = it }
        }
    }
}
