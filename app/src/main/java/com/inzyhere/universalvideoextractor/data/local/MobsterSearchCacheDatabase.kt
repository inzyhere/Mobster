package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.*
import java.io.File

@Entity(tableName="indexed_search_rows",primaryKeys=["scope","queryKey","id"],
    indices=[Index(value=["scope","queryKey","position"])])
internal data class CachedIndexedVideo(val scope:String,val queryKey:String,val id:String,val position:Int,
    val title:String,val url:String,val domain:String,val artwork:String,val creator:String,val duration:Int,val publishedAt:Long?)
@Entity(tableName="indexed_search_pages",primaryKeys=["scope","queryKey"])
internal data class CachedSearchCheckpoint(val scope:String,val queryKey:String,val writtenAt:Long)

@Dao internal interface MobsterSearchCacheDao {
    @Insert(onConflict=OnConflictStrategy.REPLACE) suspend fun insert(rows:List<CachedIndexedVideo>)
    @Upsert suspend fun checkpoint(row:CachedSearchCheckpoint)
    @Query("SELECT * FROM indexed_search_pages WHERE scope=:scope AND queryKey=:key")
    suspend fun checkpoint(scope:String,key:String):CachedSearchCheckpoint?
    @Query("SELECT * FROM indexed_search_rows WHERE scope=:scope AND queryKey=:key ORDER BY position,id")
    suspend fun rows(scope:String,key:String):List<CachedIndexedVideo>
    @Query("DELETE FROM indexed_search_rows WHERE scope=:scope AND queryKey=:key") suspend fun clearRows(scope:String,key:String)
    @Query("DELETE FROM indexed_search_pages WHERE scope=:scope AND queryKey=:key") suspend fun clearCheckpoint(scope:String,key:String)
    @Query("SELECT queryKey FROM indexed_search_pages WHERE scope=:scope ORDER BY writtenAt DESC,queryKey LIMIT -1 OFFSET 8")
    suspend fun excess(scope:String):List<String>
    @Query("DELETE FROM indexed_search_rows WHERE scope<>:scope") suspend fun purgeOtherRows(scope:String)
    @Query("DELETE FROM indexed_search_pages WHERE scope<>:scope") suspend fun purgeOtherCheckpoints(scope:String)
    @Query("DELETE FROM indexed_search_rows") suspend fun clearAllRows()
    @Query("DELETE FROM indexed_search_pages") suspend fun clearAllCheckpoints()
}

@Database(entities=[CachedIndexedVideo::class,CachedSearchCheckpoint::class],version=1,exportSchema=true)
internal abstract class MobsterSearchCacheDatabase:RoomDatabase() {
    abstract fun search():MobsterSearchCacheDao
    companion object {
        @Volatile private var singleton:MobsterSearchCacheDatabase?=null
        fun get(context:Context)=singleton ?: synchronized(this) {
            singleton ?: Room.databaseBuilder(context.applicationContext,MobsterSearchCacheDatabase::class.java,
                File(context.noBackupFilesDir,"mobster_indexed_search_cache.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { singleton=it }
        }
    }
}
