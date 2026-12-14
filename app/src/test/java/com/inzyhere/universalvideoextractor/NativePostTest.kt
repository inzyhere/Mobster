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
        for (label in listOf("Like", "Dislike", "Comments"))
            compose.onNodeWithContentDescription(label).assertHasClickAction()
        compose.onNodeWithText("Report").assertDoesNotExist()
        compose.onNodeWithContentDescription("More actions").performClick()
        for (label in listOf("Share", "Report", "Not interested", "Don’t recommend this creator"))
            compose.onNodeWithText(label).assertHasClickAction()
        compose.onNodeWithText("Report").performClick()
        compose.onNodeWithText("Report content").assertExists()
    }

    @Test fun commentSheetOpensAndCloses() {
        renderTextPost()
        compose.onNodeWithContentDescription("Comments").performClick()
        compose.onNodeWithText("Post comments").assertExists()
        compose.onNodeWithText("Close").performClick()
        compose.onNodeWithText("Post comments").assertDoesNotExist()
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
