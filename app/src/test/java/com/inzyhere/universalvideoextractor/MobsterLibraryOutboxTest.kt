package com.inzyhere.universalvideoextractor

import androidx.room.Room
import com.inzyhere.universalvideoextractor.data.local.*
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import java.io.File

@RunWith(RobolectricTestRunner::class)
class MobsterLibraryOutboxTest {
    @Test fun rejectsUnknownAndSignedDeliveryAndNeverPersistsToggle() {
        val source = "https://youtu.be/abcdefghijk"
        val unsafe = "https://private.invalid/file?token=secret"
        val input = JSONObject().put("action", "put").put("url", source)
            .put("title", "Example " + unsafe).put("thumbnail", unsafe).put("uploader", "A")
        val projected = requireNotNull(MobsterLibraryOutbox.safePayload("history", input))
        assertEquals(source, projected.getString("url"))
        assertEquals("Example", projected.getString("title"))
        assertEquals("", projected.getString("thumbnail"))
        assertFalse(projected.toString().contains("secret"))
        assertNull(MobsterLibraryOutbox.safePayload("history", input.put("url", unsafe)))
        assertNull(MobsterLibraryOutbox.safePayload("liked", JSONObject().put("action", "toggle").put("url", source)))
        assertNull(MobsterLibraryOutbox.safePayload("unknown", input))
        assertEquals("{\"action\":\"clear\"}", MobsterLibraryOutbox.safePayload("history",
            JSONObject().put("action", "clear").put("url", unsafe)).toString())
    }

    @Test fun playableReactionIsPendingUntilItsExactReceiptArrives() {
        val tracker=MobsterNativeLibrary.ReactionReceipt("mine")
        val response=JSONObject().put("liked",true).put("likeCount",3)
        tracker.accept("earlier",response)
        assertSame(MobsterNativeLibrary.PostReactionSubmission.Queued,tracker.result())
        tracker.reject("earlier",IllegalStateException("different"))
        assertSame(MobsterNativeLibrary.PostReactionSubmission.Queued,tracker.result())
        tracker.accept("mine",response)
        val confirmed=tracker.result() as MobsterNativeLibrary.PostReactionSubmission.Confirmed
        assertEquals(3,confirmed.result.getInt("likeCount"))
        val rejected=MobsterNativeLibrary.ReactionReceipt("mine")
        rejected.reject("mine",IllegalStateException("denied"))
        assertEquals("denied",runCatching { rejected.result() }.exceptionOrNull()?.message)
    }

    @Test fun actualRoomQueueSurvivesReopenMaintainsOrderAndPurgesOtherSessions() = runBlocking {
        val context = RuntimeEnvironment.getApplication()
        val path = File(context.noBackupFilesDir, "test-outbox-${System.nanoTime()}.db")
        fun open() = Room.databaseBuilder(context, MobsterLibraryOutboxDatabase::class.java,path.absolutePath).build()
        var db = open()
        try {
            val a = LibraryOutboxRow(scope="a", mutationId="one", kind="history", payload="{\"action\":\"clear\"}", createdAt=1)
            val b = a.copy(mutationId="two", createdAt=2)
            val c = a.copy(scope="b", mutationId="three")
            db.outbox().insert(a); db.outbox().insert(b); db.outbox().insert(c)
            db.close()
            db = open()
            assertEquals(2, db.outbox().count("a"))
            assertEquals("one", db.outbox().first("a")?.mutationId)
            db.outbox().delete("a", "one")
            assertEquals("two", db.outbox().first("a")?.mutationId)
            db.outbox().purgeOther("a")
            assertNull(db.outbox().first("b"))
            assertEquals(1, db.outbox().count("a"))
        } finally { db.close(); path.delete(); File(path.path+"-wal").delete(); File(path.path+"-shm").delete() }
    }
}
