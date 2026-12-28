package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.*
import java.io.File

@Entity(tableName = "library_outbox", indices = [Index(value = ["scope", "sequence"]), Index(value = ["mutationId"], unique = true)])
internal data class LibraryOutboxRow(
    @PrimaryKey(autoGenerate = true) val sequence: Long = 0L,
    val scope: String, val mutationId: String, val kind: String, val payload: String, val createdAt: Long
)

@Dao internal interface LibraryOutboxDao {
    @Insert suspend fun insert(row: LibraryOutboxRow)
    @Query("SELECT COUNT(*) FROM library_outbox WHERE scope=:scope") suspend fun count(scope: String): Int
    @Query("SELECT * FROM library_outbox WHERE scope=:scope ORDER BY sequence LIMIT 1")
    suspend fun first(scope: String): LibraryOutboxRow?
    @Query("DELETE FROM library_outbox WHERE scope=:scope AND mutationId=:id") suspend fun delete(scope: String, id: String)
    @Query("DELETE FROM library_outbox WHERE scope<>:scope") suspend fun purgeOther(scope: String)
    @Query("DELETE FROM library_outbox") suspend fun clear()
}

@Database(entities = [LibraryOutboxRow::class], version = 1, exportSchema = true)
internal abstract class MobsterLibraryOutboxDatabase : RoomDatabase() {
    abstract fun outbox(): LibraryOutboxDao
    companion object {
        @Volatile private var instance: MobsterLibraryOutboxDatabase? = null
        fun get(context: Context): MobsterLibraryOutboxDatabase = instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext, MobsterLibraryOutboxDatabase::class.java,
                File(context.noBackupFilesDir, "mobster_library_outbox.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { instance = it }
        }
    }
}
