package com.inzyhere.universalvideoextractor.data.local

import androidx.room.*
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase

/** No captions, private media, credentials or conversation contents. */
@Entity(tableName="story_tray")
internal data class StoryTraySnapshot(@PrimaryKey val owner:String,val entries:String,val updated:Long)

@Dao
internal interface MobsterStoryDao {
    @Query("SELECT * FROM story_tray WHERE owner=:owner") suspend fun read(owner:String):StoryTraySnapshot?
    @Insert(onConflict=OnConflictStrategy.REPLACE) suspend fun save(value:StoryTraySnapshot)
    @Query("DELETE FROM story_tray WHERE owner!=:owner OR updated<:cutoff") suspend fun prune(owner:String,cutoff:Long)
    @Query("DELETE FROM story_tray") suspend fun clear()
}

internal val ADD_STORY_TRAY=object:Migration(2,3) {
    override fun migrate(db:SupportSQLiteDatabase) {
        db.execSQL("CREATE TABLE IF NOT EXISTS story_tray (owner TEXT NOT NULL PRIMARY KEY, entries TEXT NOT NULL, updated INTEGER NOT NULL)")
    }
}
