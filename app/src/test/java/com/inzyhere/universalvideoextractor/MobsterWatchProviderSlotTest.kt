package com.inzyhere.universalvideoextractor

import android.app.Application
import android.widget.TextView
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Mock provider view (no web/network traffic). The production slot sees the
 * same expansion fractions, size changes, visibility and identity as Watch. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], application = Application::class)
class MobsterWatchProviderSlotTest {
    @get:Rule val compose = createComposeRule()
    @Test fun sameProviderViewSurvivesCompactAndExpandedUntilUnsafeOrClosed() {
        var fraction by mutableFloatStateOf(1f)
        var compactFits by mutableStateOf(true)
        var modal by mutableStateOf(false)
        var id by mutableStateOf("abcdefghijk")
        var factories = 0
        var released = 0
        val viewport = MobsterYouTubeEmbedContract.compactViewport(300f, 600f, false)!!
        compose.setContent {
            val width = viewport.width + (300f - viewport.width) * fraction
            val height = viewport.height + (240f - viewport.height) * fraction
            Box(Modifier.size(width.dp, height.dp)) {
                MobsterWatchProviderSlot(id,
                    mount = MobsterYouTubeEmbedContract.shouldMountWatch(fraction, compactFits, modal),
                    player = {
                        AndroidView(factory = { context ->
                            factories++
                            TextView(context).apply { text = "Mock visible provider" }
                        }, onRelease = { released++ })
                    }, poster = {})
            }
        }
        for (p in listOf(.9f, .5f, .1f, 0f, .2f, .6f, 1f)) {
            compose.runOnIdle { fraction = p }
            compose.waitForIdle()
            compose.runOnIdle { assertEquals(1, factories); assertEquals(0, released) }
        }
        compose.runOnIdle { modal = true }
        compose.waitForIdle()
        compose.runOnIdle { assertEquals(1, released); modal = false }
        compose.waitForIdle()
        compose.runOnIdle { assertEquals(2, factories); fraction = 0f; compactFits = false }
        compose.waitForIdle()
        compose.runOnIdle { assertEquals(2, released); compactFits = true }
        compose.waitForIdle()
        compose.runOnIdle { assertEquals(3, factories); id = "zyxwvutsrqp" }
        compose.waitForIdle()
        compose.runOnIdle { assertEquals(4, factories); assertEquals(3, released) }
    }
}
