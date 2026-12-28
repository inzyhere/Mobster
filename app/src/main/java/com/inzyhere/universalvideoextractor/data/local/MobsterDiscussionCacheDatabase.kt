package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.*
import java.io.File

@Entity(tableName="discussion_rows",primaryKeys=["scope","post","thread","commentId"],
    indices=[Index(value=["scope","post","thread","position"])])
internal data class CachedDiscussionComment(val scope:String,val post:String,val thread:String,
    val commentId:String,val position:Int,val payload:String)
@Entity(tableName="discussion_checkpoints",primaryKeys=["scope","post","thread"])
internal data class DiscussionCheckpoint(val scope:String,val post:String,val thread:String,val writtenAt:Long)

@Dao internal interface MobsterDiscussionCacheDao {
    @Insert(onConflict=OnConflictStrategy.REPLACE) suspend fun insert(rows:List<CachedDiscussionComment>)
    @Upsert suspend fun checkpoint(row:DiscussionCheckpoint)
    @Query("SELECT * FROM discussion_rows WHERE scope=:scope AND post=:post AND thread=:thread ORDER BY position,commentId")
    suspend fun rows(scope:String,post:String,thread:String):List<CachedDiscussionComment>
    @Query("SELECT * FROM discussion_checkpoints WHERE scope=:scope AND post=:post AND thread=:thread")
    suspend fun checkpoint(scope:String,post:String,thread:String):DiscussionCheckpoint?
    @Query("DELETE FROM discussion_rows WHERE scope=:scope AND post=:post AND thread=:thread")
    suspend fun clearRows(scope:String,post:String,thread:String)
    @Query("DELETE FROM discussion_checkpoints WHERE scope=:scope AND post=:post AND thread=:thread")
    suspend fun clearCheckpoint(scope:String,post:String,thread:String)
    @Query("SELECT * FROM discussion_checkpoints WHERE scope=:scope ORDER BY writtenAt DESC,post,thread LIMIT -1 OFFSET 12")
    suspend fun excess(scope:String):List<DiscussionCheckpoint>
    @Query("DELETE FROM discussion_rows WHERE scope=:scope AND post=:post") suspend fun clearPostRows(scope:String,post:String)
    @Query("DELETE FROM discussion_checkpoints WHERE scope=:scope AND post=:post") suspend fun clearPostPages(scope:String,post:String)
    @Query("DELETE FROM discussion_rows WHERE scope<>:scope") suspend fun purgeOtherRows(scope:String)
    @Query("DELETE FROM discussion_checkpoints WHERE scope<>:scope") suspend fun purgeOtherPages(scope:String)
    @Query("DELETE FROM discussion_rows") suspend fun clearAllRows()
    @Query("DELETE FROM discussion_checkpoints") suspend fun clearAllPages()
}

@Database(entities=[CachedDiscussionComment::class,DiscussionCheckpoint::class],version=1,exportSchema=true)
internal abstract class MobsterDiscussionCacheDatabase:RoomDatabase() {
    abstract fun discussion():MobsterDiscussionCacheDao
    companion object {
        @Volatile private var singleton:MobsterDiscussionCacheDatabase?=null
        fun get(context:Context)=singleton ?: synchronized(this) {
            singleton ?: Room.databaseBuilder(context.applicationContext,MobsterDiscussionCacheDatabase::class.java,
                File(context.noBackupFilesDir,"mobster_discussion_cache.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { singleton=it }
        }
    }
}
