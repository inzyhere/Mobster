package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.*
import java.io.File

@Entity(tableName="native_feed_metadata",primaryKeys=["scope","surface","identity"],
    indices=[Index(value=["scope","surface","position"])])
internal data class CachedNativeFeedPost(val scope:String,val surface:String,val identity:String,
    val position:Int,val metadata:String)

@Entity(tableName="native_feed_checkpoint",primaryKeys=["scope","surface"])
internal data class NativeFeedCheckpoint(val scope:String,val surface:String,val writtenAt:Long)

@Dao internal interface MobsterNativeFeedCacheDao {
    @Insert(onConflict=OnConflictStrategy.REPLACE) suspend fun insert(rows:List<CachedNativeFeedPost>)
    @Upsert suspend fun checkpoint(row:NativeFeedCheckpoint)
    @Query("SELECT * FROM native_feed_metadata WHERE scope=:scope AND surface=:surface ORDER BY position,identity")
    suspend fun rows(scope:String,surface:String):List<CachedNativeFeedPost>
    @Query("SELECT * FROM native_feed_checkpoint WHERE scope=:scope AND surface=:surface")
    suspend fun checkpoint(scope:String,surface:String):NativeFeedCheckpoint?
    @Query("DELETE FROM native_feed_metadata WHERE scope=:scope AND surface=:surface")
    suspend fun clear(scope:String,surface:String)
    @Query("DELETE FROM native_feed_checkpoint WHERE scope=:scope AND surface=:surface")
    suspend fun clearCheckpoint(scope:String,surface:String)
    @Query("DELETE FROM native_feed_metadata WHERE scope<>:scope") suspend fun purgeOtherRows(scope:String)
    @Query("DELETE FROM native_feed_checkpoint WHERE scope<>:scope") suspend fun purgeOtherCheckpoints(scope:String)
    @Query("DELETE FROM native_feed_metadata") suspend fun clearAllRows()
    @Query("DELETE FROM native_feed_checkpoint") suspend fun clearAllCheckpoints()
}
@Database(entities=[CachedNativeFeedPost::class,NativeFeedCheckpoint::class],version=1,exportSchema=true)
internal abstract class MobsterNativeFeedCacheDatabase:RoomDatabase() {
    abstract fun nativeFeed():MobsterNativeFeedCacheDao
    companion object {
        @Volatile private var singleton:MobsterNativeFeedCacheDatabase?=null
        fun get(context:Context)=singleton ?: synchronized(this) {
            singleton ?: Room.databaseBuilder(context.applicationContext,MobsterNativeFeedCacheDatabase::class.java,
                File(context.noBackupFilesDir,"mobster_native_feed_metadata.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { singleton=it }
        }
    }
}
