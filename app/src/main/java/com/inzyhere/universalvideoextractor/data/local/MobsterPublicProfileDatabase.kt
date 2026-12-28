package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.paging.PagingSource
import androidx.room.*
import java.io.File

@Entity(tableName="visitor_profile_header",primaryKeys=["scope","target"])
internal data class CachedVisitorHeader(val scope:String,val target:String,val metadata:String,val writtenAt:Long)
@Entity(tableName="visitor_profile_rows",primaryKeys=["scope","target","tab","identity"],
    indices=[Index(value=["scope","target","tab","position"])])
internal data class CachedVisitorMedia(val scope:String,val target:String,val tab:String,val identity:String,
    val position:Int,val metadata:String)
@Entity(tableName="visitor_profile_pages",primaryKeys=["scope","target","tab"])
internal data class VisitorProfileCheckpoint(val scope:String,val target:String,val tab:String,val nextCursor:String?,
    val writtenAt:Long,val revision:Long)

@Dao internal interface MobsterPublicProfileDao {
    @Upsert suspend fun saveHeader(row:CachedVisitorHeader)
    @Upsert suspend fun savePage(row:VisitorProfileCheckpoint)
    @Insert(onConflict=OnConflictStrategy.IGNORE) suspend fun insert(rows:List<CachedVisitorMedia>)
    @Query("SELECT * FROM visitor_profile_header WHERE scope=:scope AND target=:target")
    suspend fun header(scope:String,target:String):CachedVisitorHeader?
    @Query("SELECT * FROM visitor_profile_pages WHERE scope=:scope AND target=:target AND tab=:tab")
    suspend fun checkpoint(scope:String,target:String,tab:String):VisitorProfileCheckpoint?
    @Query("SELECT * FROM visitor_profile_rows WHERE scope=:scope AND target=:target AND tab=:tab ORDER BY position,identity")
    fun pagingSource(scope:String,target:String,tab:String):PagingSource<Int,CachedVisitorMedia>
    @Query("SELECT COUNT(*) FROM visitor_profile_rows WHERE scope=:scope AND target=:target AND tab=:tab")
    suspend fun count(scope:String,target:String,tab:String):Int
    @Query("SELECT MAX(position) FROM visitor_profile_rows WHERE scope=:scope AND target=:target AND tab=:tab")
    suspend fun lastPosition(scope:String,target:String,tab:String):Int?
    @Query("DELETE FROM visitor_profile_rows WHERE scope=:scope AND target=:target AND tab=:tab") suspend fun clearRows(scope:String,target:String,tab:String)
    @Query("DELETE FROM visitor_profile_pages WHERE scope=:scope AND target=:target AND tab=:tab") suspend fun clearPage(scope:String,target:String,tab:String)
    @Query("DELETE FROM visitor_profile_header WHERE scope=:scope AND target=:target") suspend fun clearHeader(scope:String,target:String)
    @Query("SELECT target FROM visitor_profile_pages WHERE scope=:scope GROUP BY target ORDER BY MAX(writtenAt) DESC,target LIMIT -1 OFFSET 10")
    suspend fun excessMedia(scope:String):List<String>
    @Query("SELECT target FROM visitor_profile_header WHERE scope=:scope ORDER BY writtenAt DESC,target LIMIT -1 OFFSET 10")
    suspend fun excess(scope:String):List<String>
    @Query("DELETE FROM visitor_profile_rows WHERE scope<>:scope") suspend fun purgeOtherRows(scope:String)
    @Query("DELETE FROM visitor_profile_pages WHERE scope<>:scope") suspend fun purgeOtherPages(scope:String)
    @Query("DELETE FROM visitor_profile_header WHERE scope<>:scope") suspend fun purgeOtherHeaders(scope:String)
    @Query("DELETE FROM visitor_profile_rows") suspend fun clearAllRows()
    @Query("DELETE FROM visitor_profile_pages") suspend fun clearAllPages()
    @Query("DELETE FROM visitor_profile_header") suspend fun clearAllHeaders()
}

@Database(entities=[CachedVisitorHeader::class,CachedVisitorMedia::class,VisitorProfileCheckpoint::class],version=1,exportSchema=true)
internal abstract class MobsterPublicProfileDatabase:RoomDatabase() {
    abstract fun profile():MobsterPublicProfileDao
    companion object {
        @Volatile private var singleton:MobsterPublicProfileDatabase?=null
        fun get(context:Context)=singleton ?: synchronized(this) {
            singleton ?: Room.databaseBuilder(context.applicationContext,MobsterPublicProfileDatabase::class.java,
                File(context.noBackupFilesDir,"mobster_public_profile_cache.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { singleton=it }
        }
    }
}
