package com.inzyhere.universalvideoextractor

import android.app.Application
import androidx.compose.foundation.layout.*
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class NativePostTest {
    @get:Rule val compose = createComposeRule()

    @Test fun gallerySwipesBothDirectionsAndStopsAtEnds() {
        compose.setContent {
            Column(Modifier.width(260.dp).testTag("gallery")) {
                NativeCarousel(7) { index, _ -> Text("Photo $index") }
            }
        }
        compose.onNodeWithText("1/7").assertIsDisplayed()
        repeat(7) { compose.onNodeWithTag("gallery").performTouchInput { swipeLeft() } }
        compose.onNodeWithText("7/7").assertIsDisplayed()
        compose.onNodeWithTag("gallery").performTouchInput { swipeRight() }
        compose.onNodeWithText("6/7").assertIsDisplayed()
    }

    @Test fun onePhotoHasNoCounter() {
        compose.setContent { Column { NativeCarousel(1) { _, _ -> Text("One photo") } } }
        compose.onNodeWithText("1/1").assertDoesNotExist()
    }

    private fun renderTextPost() {
        val post = NativePost(JSONObject().put("postId","11111111-1111-4111-8111-111111111111")
            .put("postType","text").put("body","A community update").put("username","ellie"))
        compose.setContent { NativePostCard("viewer", post, onHide = {}) }
    }

    @Test fun secondaryActionsOpenFromMenu() {
        renderTextPost()
        compose.onNodeWithText("A community update").assertIsDisplayed()
        compose.onNodeWithText("@ellie").assertIsDisplayed()
        val identityTop = compose.onNodeWithText("@ellie").fetchSemanticsNode().boundsInRoot.top
        val bodyTop = compose.onNodeWithText("A community update").fetchSemanticsNode().boundsInRoot.top
        val actionsTop = compose.onNodeWithContentDescription("Like").fetchSemanticsNode().boundsInRoot.top
        assertTrue(identityTop < bodyTop)
        assertTrue(bodyTop < actionsTop)
        for (label in listOf("Like", "Comments", "Share"))
            compose.onNodeWithContentDescription(label).assertHasClickAction()
        compose.onNodeWithText("Report").assertDoesNotExist()
        compose.onNodeWithContentDescription("More actions").performClick()
        for (label in listOf("Dislike", "Report", "Not interested", "Don’t recommend this creator"))
            compose.onNodeWithText(label).assertHasClickAction()
        compose.onNodeWithText("Report").performClick()
        compose.onNodeWithText("Report content").assertExists()
    }

    @Test fun signedOutCommentSheetOpensAndClosesWithoutPrivateContent() {
        renderTextPost()
        compose.onNodeWithContentDescription("Comments").performClick()
        compose.onNodeWithText("Comments").assertExists()
        compose.onNodeWithText("Sign in to view comments.").assertIsDisplayed()
        compose.onNodeWithContentDescription("Close comments").performClick()
        compose.onNodeWithText("Comments").assertDoesNotExist()
    }

    @Test fun mixedVerticalRowsKeepMediaIdentitiesSeparate() {
        val id="11111111-1111-4111-8111-111111111111"
        val image=NativePost(JSONObject().put("postId",id).put("postType","image"))
        val clip=ShortFeedVideo("https://www.youtube.com/shorts/abcdefghijk","Clip","","Creator","YouTube",30)
        val photo=ShortFeedVideo(image.reference,"Photo","","Creator","Mobster",0,imagePost=image)
        val live=MobsterNativeLiveApi.Room(id,id,id,"Live","Creator","live",
            java.time.Instant.parse("2026-12-15T06:00:00Z"),java.time.Instant.parse("2026-12-15T07:00:00Z"),
            0L,true)
        val room=ShortFeedVideo(communityRoomKey(live),"Live","","Creator","Mobster",0,liveRoom=live)
        assertTrue(clip.isClip)
        assertFalse(photo.isClip)
        assertFalse(room.isClip)
        assertEquals("image",photo.mediaType)
        assertEquals("live",room.mediaType)
        assertNotEquals(shortsDedupKey(photo),shortsDedupKey(room))
        assertEquals(listOf(clip),listOf(clip,photo,room).filter { it.isClip })
    }

    @Test fun immersiveCarouselUsesBoundedViewport() {
        compose.setContent {
            Column(Modifier.width(260.dp).height(320.dp).testTag("immersive-gallery")) {
                NativeCarousel(3,modifier=Modifier.weight(1f),immersive=true) { index, _ -> Text("Photo $index") }
                Text("Post footer")
            }
        }
        compose.onNodeWithText("1/3").assertIsDisplayed()
        compose.onNodeWithText("Post footer").assertIsDisplayed()
        compose.onNodeWithTag("immersive-gallery").performTouchInput { swipeLeft() }
        compose.onNodeWithText("2/3").assertIsDisplayed()
    }

    @Test fun carouselVideoReusesMobsterControlsAndTenSecondGestures() {
        val position = androidx.compose.runtime.mutableLongStateOf(15_000L)
        var toggles = 0
        compose.setContent {
            Column(Modifier.width(280.dp)) {
                NativeCarousel(2) { index, _ ->
                    if (index == 0) MobsterInlinePlayerControls(mediaKey = "attachment-a",
                        isPlaying = false, positionMs = position.longValue, durationMs = 45_000L,
                        seekEnabled = true, buffering = false,
                        onPlayPause = { toggles++ }, onSeek = { position.longValue = it },
                        modifier = Modifier.fillMaxSize().testTag("inline-video"))
                    else Text("Next attachment")
                }
            }
        }
        compose.onNodeWithContentDescription("Play").assertHasClickAction().performClick()
        compose.runOnIdle { assertEquals(1, toggles) }
        compose.onNodeWithContentDescription("Next video").assertDoesNotExist()
        compose.onNodeWithContentDescription("Enter fullscreen").assertDoesNotExist()
        compose.onNodeWithTag("inline-video").performTouchInput {
            doubleClick(androidx.compose.ui.geometry.Offset(width * .85f, height * .25f))
        }
        compose.runOnIdle { assertEquals(25_000L, position.longValue) }
        compose.onNodeWithTag("inline-video").performTouchInput {
            doubleClick(androidx.compose.ui.geometry.Offset(width * .15f, height * .25f))
        }
        compose.runOnIdle { assertEquals(15_000L, position.longValue) }
        compose.onNodeWithTag("inline-video").performTouchInput { swipeLeft() }
        compose.onNodeWithText("2/2").assertIsDisplayed()
        compose.onNodeWithText("Next attachment").assertIsDisplayed()
    }

    @Test fun uploadedShortClassificationSurvivesProfileProjection() {
        val id = "11111111-1111-4111-8111-111111111111"
        fun asset(kind: String = "video", duration: Long = 21_154L, short: Any? = true): NativePost {
            val row = JSONObject().put("assetId", id).put("mediaType", kind).put("durationMs", duration)
            if (short != null) row.put("isShort", short)
            return NativePost(row)
        }
        assertTrue(asset().isKnownShort)
        assertFalse(asset(duration = 180_001L).isKnownShort)
        assertFalse(asset(short = null).isKnownShort)
        assertFalse(asset(short = false).isKnownShort)
        assertFalse(asset(short = "true").isKnownShort)
        assertFalse(asset(kind = "audio").isKnownShort)
        val carousel = NativePost(JSONObject().put("postId", id).put("postType", "video")
            .put("isShort", true).put("durationMs", 21_154L)
            .put("attachmentContentIds", org.json.JSONArray(listOf(id, "22222222-2222-4222-8222-222222222222")))
            .put("attachmentMediaTypes", org.json.JSONArray(listOf("video", "image"))))
        assertFalse(carousel.isKnownShort)
    }

    @Test fun nativeRowsAndIdentities() {
        val asset = NativePost(JSONObject().put("assetId","11111111-1111-4111-8111-111111111111")
            .put("title","VID_123.MP4").put("mediaType","video").put("username","ana"))
        assertEquals("@ana", asset.title)
        assertTrue(asset.reference.endsWith("/community/assets/" + asset.id))
        assertEquals(listOf("a","1","b","c","d","2","3"),
            mixNativeRows(listOf("a","b","c","d"),listOf("1","2","3")).map { it.first ?: it.second })
        assertEquals(socialEmbed("https://twitter.com/test/status/123"),socialEmbed("https://x.com/user/status/123?s=2"))
        assertNull(socialEmbed("https://x.com@other.example/user/status/123"))
        assertNull(socialEmbed("https://facebook.com/watch/?v=41&v=42"))
        assertNotEquals(MobsterFeedIdentity.key("https://x.com/user/status/123/video/2"),
            MobsterFeedIdentity.key("https://x.com/user/status/123/video/3"))
        assertNotEquals(socialEmbed("https://instagram.com/p/Abc/"),socialEmbed("https://instagram.com/p/abc/"))
        assertEquals(socialEmbed("https://www.facebook.com/me/videos/41"),socialEmbed("https://facebook.com/watch/?v=41"))
    }
}
