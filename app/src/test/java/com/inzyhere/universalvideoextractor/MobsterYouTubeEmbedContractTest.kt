package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterYouTubeEmbedContractTest {
    @Test fun originIdentifiesActualAppAndUsesOfficialApi() {
        val origin = MobsterYouTubeEmbedContract.origin("online.mobster")
        assertEquals("https://online.mobster", origin)
        val html = MobsterYouTubeEmbedContract.html("h5NvTTOlOtI", origin, 12500, true, false)
        assertTrue(html.contains("https://www.youtube.com/embed/h5NvTTOlOtI?"))
        assertTrue(html.contains("origin=https%3A%2F%2Fonline.mobster"))
        assertTrue(html.contains("strict-origin-when-cross-origin"))
        assertTrue(html.contains("https://www.youtube.com/iframe_api"))
        assertTrue(html.contains("controls=1"))
        assertTrue(html.contains("start=12"))
        assertFalse(html.contains("googlevideo.com"))
        assertFalse(html.contains("controls=0"))
    }

    @Test fun visibleIframeOwnsItsControlsAndFullscreen() {
        val origin = MobsterYouTubeEmbedContract.origin("online.mobster")
        val watch = MobsterYouTubeEmbedContract.html("abcdefghijk", origin, 0, false, false, fullscreen = true)
        val shorts = MobsterYouTubeEmbedContract.html("abcdefghijk", origin, 0, true, true)
        assertTrue(watch.contains("<iframe id=\"player\""))
        assertTrue(watch.contains("position:absolute;inset:0;display:block;width:100%;height:100%"))
        assertTrue(watch.contains("allowfullscreen"))
        assertTrue(watch.contains("fs=1"))
        assertTrue(shorts.contains("fs=0"))
        assertTrue(watch.contains("new YT.Player('player'"))
        assertFalse(watch.contains("width:'100%'"))
        assertTrue(watch.contains("send('ready',1)"))
        assertTrue(watch.contains("visibilitychange"))
    }

    @Test fun cannotInjectUntrustedUrlOrScript() {
        for (id in listOf("bad", "abcdefghijk'","<script>alert(1)</script>")) {
            assertThrows(IllegalArgumentException::class.java) {
                MobsterYouTubeEmbedContract.html(id, "https://online.mobster", 0, false, false)
            }
        }
        assertThrows(IllegalArgumentException::class.java) {
            MobsterYouTubeEmbedContract.origin("invalid/path")
        }
    }

    @Test fun providerDenialIsExplicitNotAnExtractionFallback() {
        assertTrue(MobsterYouTubeEmbedContract.errorMessage(150).contains("does not allow"))
        assertTrue(MobsterYouTubeEmbedContract.errorMessage(153).contains("identity"))
        assertTrue(MobsterYouTubeEmbedContract.errorMessage(100).contains("unavailable"))
    }
}
