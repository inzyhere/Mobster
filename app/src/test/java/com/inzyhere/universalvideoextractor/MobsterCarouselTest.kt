package com.inzyhere.universalvideoextractor

import android.app.Application
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.IOException
import java.util.UUID

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class MobsterCarouselTest {
    @get:Rule val compose = createComposeRule()
    private fun id() = UUID.randomUUID().toString()
    private fun local(mime: String, size: Long = 64) = PostAttachment.local(
        MobsterNativeUpload.Selection(Uri.parse("content://gallery/" + id()), "file", mime, size))

    @Test fun interleavedFilesRetryFromJournalAndPublishOnlyOnce() = runBlocking<Unit> {
        val photo = local("image/jpeg")
        val clip = local("video/mp4", 1_073_741_824)
        val existing = PostAttachment(id(), "video")
        val journal = MobsterBackgroundPost.payload(" Shared caption ", listOf(photo, existing, clip), true).toString()
        val staged = mutableMapOf<String,String>()
        var publishCalls = 0
        var offline = true
        suspend fun run() = MobsterBackgroundPost.submit(JSONObject(journal), { true }, { file, index, total ->
            assertEquals(2, total)
            if (index == 1 && offline) throw IOException()
            JSONObject().put("state","verified").put("publicationState","draft")
                .put("contentId",staged.getOrPut(file.key) { id() })
        }, { request ->
            publishCalls++
            assertEquals("Shared caption",request.getString("body"))
            assertEquals("image",request.getString("postType"))
            val ids = request.getJSONArray("attachmentContentIds")
            assertEquals(listOf(staged[photo.key], existing.key, staged[clip.key]),List(ids.length()) { ids.getString(it) })
            request.put("postId",id())
        })
        try { run(); fail() } catch (_: IOException) {}
        assertEquals(0,publishCalls)
        offline = false
        run()
        assertEquals(2,staged.size)
        assertEquals(1,publishCalls)
    }

    @Test fun cancellationRejectionAndInvalidSizeNeverReachPublication() = runBlocking<Unit> {
        val items = listOf(local("video/mp4"), local("image/png"))
        var active = true
        val payload = MobsterBackgroundPost.payload("",items,true)
        try {
            MobsterBackgroundPost.submit(payload, { active }, { _,_,_ ->
                active = false
                JSONObject().put("state","verified").put("publicationState","draft").put("contentId",id())
            }, { error("unexpected publish") })
            fail()
        } catch (e: IllegalStateException) { assertFalse(active); assertNotEquals("unexpected publish",e.message) }
        val result = MobsterBackgroundPost.submit(payload, {true}, { _,_,_ ->
            JSONObject().put("state","rejected")
        }, { error("unexpected publish") })
        assertEquals(1,result.getInt("failedPosition"))
        assertThrows(IllegalArgumentException::class.java) {
            PostAttachment.decode(local("image/png",1_073_741_825).encode())
        }
    }

    @Test fun legacyQueueAndSingleMediaUseOriginalShape() = runBlocking<Unit> {
        for (kind in listOf("image","video","audio")) {
            val item = PostAttachment(id(),kind)
            val old = JSONObject().put("body","").put("existingAttachments",JSONArray().put(item.encode()))
                .put("localAttachments",JSONArray())
            MobsterBackgroundPost.submit(old,{true},{ _,_,_ -> error("no transfer") }, {
                assertEquals(item.key,it.getString("attachmentContentId"))
                assertFalse(it.has("attachmentContentIds"))
                it.put("postId",id())
            })
        }
    }

    @Test fun durableQueueSurvivesLeavingComposerAndCancellation() = runBlocking<Unit> {
        val app = org.robolectric.RuntimeEnvironment.getApplication()
        if (!androidx.work.WorkManager.isInitialized()) {
            androidx.work.WorkManager.initialize(app, androidx.work.Configuration.Builder().build())
        }
        // Bind only the test identity, with no live session or network credentials.
        @Suppress("UNCHECKED_CAST")
        val account = MobsterSession::class.java.getDeclaredField("owner")
            .apply { isAccessible = true }.get(MobsterSession) as kotlinx.coroutines.flow.MutableStateFlow<String?>
        val owner = id()
        val job = id()
        val files = listOf(PostAttachment(id(),"video"), PostAttachment(id(),"image"))
        val queue = MobsterBackgroundUploads
        account.value = owner
        try {
            val item = MobsterBackgroundUploads.Item(owner, job, "Post", "post",
                MobsterBackgroundPost.payload("One", files, false))
            repeat(2) { queue.enqueue(app, owner, listOf(item)) }
            assertEquals("queued", queue.items(app,owner).single().state)
            account.value = id()
            assertTrue(queue.items(app,owner).isEmpty())
            account.value = owner
            // No remembered UI state or original payload is used for recovery.
            val restored = requireNotNull(queue.read(app,owner,job))
            assertEquals(files,PostAttachment.read(restored.payload))
            queue.cancel(app,owner,job)
            assertEquals("cancelled",queue.items(app,owner).single().state)
            assertFalse(queue.begin(app,restored,id()))
            queue.retry(app,owner,job)
            assertEquals("queued",queue.items(app,owner).single().state)
            queue.cancel(app,owner,job)
        } finally { account.value = null }
    }

    @Test fun videoFirstHasOneParentAndOrderedKinds() {
        val parent = id()
        val ids = listOf(id(), id(), id())
        val kinds = listOf("video","image","video")
        val post = NativePost(JSONObject().put("postId",parent).put("postType","video")
            .put("attachmentContentIds",JSONArray(ids)).put("attachmentMediaTypes",JSONArray(kinds)))
        assertTrue(post.carousel)
        assertEquals(ids,post.pages.map { it.key })
        assertEquals(kinds,post.pages.map { it.kind })
        assertTrue(post.reference.endsWith(parent))
    }

    @Test fun numberedGridMovesAndRemovesInBothThemes() {
        val first = local("image/png")
        val second = local("video/mp4")
        var items by mutableStateOf(listOf(first,second))
        var dark by mutableStateOf(false)
        compose.setContent {
            MaterialTheme(colorScheme = if (dark) darkColorScheme() else lightColorScheme()) {
                Column(Modifier.width(280.dp)) {
                    PostSelectionPreview("viewer",items,true,true,{}, { items = it })
                }
            }
        }
        compose.onNodeWithContentDescription("image 1 of 2").assertHasClickAction().assertIsSelected()
        compose.onNodeWithContentDescription("Move later").assertWidthIsAtLeast(48.dp)
            .assertHeightIsAtLeast(48.dp).performClick()
        compose.runOnIdle { assertEquals(listOf(second,first),items); dark = true }
        compose.onNodeWithContentDescription("video 1 of 2").performClick()
        compose.waitForIdle()
        compose.onNodeWithContentDescription("Remove attachment 1").performClick()
        compose.runOnIdle { assertEquals(listOf(first), items) }
    }
}
