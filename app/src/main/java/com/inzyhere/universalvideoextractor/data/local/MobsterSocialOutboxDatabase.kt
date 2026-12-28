package com.inzyhere.universalvideoextractor.data.local

import android.content.Context
import androidx.room.*
import java.io.File

@Entity(tableName="social_outbox",indices=[Index(value=["scope","sequence"]),Index(value=["mutationId"],unique=true)])
internal data class SocialOutboxRow(@PrimaryKey(autoGenerate=true) val sequence:Long=0,
    val scope:String,val mutationId:String,val route:String,val payload:String,val createdAt:Long)

@Dao internal interface MobsterSocialOutboxDao {
    @Insert suspend fun insert(row:SocialOutboxRow)
    @Query("SELECT COUNT(*) FROM social_outbox WHERE scope=:scope") suspend fun count(scope:String):Int
    @Query("SELECT * FROM social_outbox WHERE scope=:scope ORDER BY sequence LIMIT 1")
    suspend fun first(scope:String):SocialOutboxRow?
    @Query("DELETE FROM social_outbox WHERE scope=:scope AND mutationId=:id") suspend fun delete(scope:String,id:String)
    @Query("DELETE FROM social_outbox WHERE scope<>:scope") suspend fun purgeOther(scope:String)
    @Query("DELETE FROM social_outbox") suspend fun clear()
}

@Database(entities=[SocialOutboxRow::class],version=1,exportSchema=true)
internal abstract class MobsterSocialOutboxDatabase:RoomDatabase() {
    abstract fun outbox():MobsterSocialOutboxDao
    companion object {
        @Volatile private var instance:MobsterSocialOutboxDatabase?=null
        fun get(context:Context):MobsterSocialOutboxDatabase=instance ?: synchronized(this) {
            instance ?: Room.databaseBuilder(context.applicationContext,MobsterSocialOutboxDatabase::class.java,
                File(context.noBackupFilesDir,"mobster_social_outbox.db").absolutePath)
                .setJournalMode(JournalMode.WRITE_AHEAD_LOGGING).build().also { instance=it }
        }
    }
}
