package com.inzyhere.universalvideoextractor

import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import java.io.File

@RunWith(RobolectricTestRunner::class)
class MobsterSocialOutboxDatabaseTest {
    @Test fun durableOrderAccountFenceAndStableMutationId()=runBlocking {
        val context=RuntimeEnvironment.getApplication()
        val file=File(context.cacheDir,"social-outbox-test.db")
        android.database.sqlite.SQLiteDatabase.deleteDatabase(file)
        fun open()=Room.databaseBuilder(context,MobsterSocialOutboxDatabase::class.java,file.absolutePath).build()
        val first=SocialOutboxRow(scope="one",mutationId="receipt-one",route="/me/follow",payload="{}",createdAt=1)
        val second=first.copy(mutationId="receipt-two",createdAt=2)
        val writer=open()
        try {
            writer.outbox().insert(first); writer.outbox().insert(second)
            writer.outbox().insert(first.copy(scope="two",mutationId="other"))
        } finally { writer.close() }
        val reader=open()
        try {
            val dao=reader.outbox()
            assertEquals("receipt-one",dao.first("one")?.mutationId)
            dao.delete("two","receipt-one")
            assertEquals("receipt-one",dao.first("one")?.mutationId)
            dao.purgeOther("one")
            assertNull(dao.first("two"))
            dao.delete("one","receipt-one")
            assertEquals("receipt-two",dao.first("one")?.mutationId)
            assertEquals(1,dao.count("one"))
        } finally { reader.close() }
        android.database.sqlite.SQLiteDatabase.deleteDatabase(file)
        Unit
    }
}
