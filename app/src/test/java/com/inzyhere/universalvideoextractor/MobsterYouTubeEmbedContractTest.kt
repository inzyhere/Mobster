package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test

class MobsterYouTubeEmbedContractTest {
    @Test fun originIdentifiesActualAppAndUsesOfficialApi() {
        val origin = MobsterYouTubeEmbedContract.origin("online.mobster")
        assertEquals("https://online.mobster", origin)
        val html = MobsterYouTubeEmbedContract.html("h5NvTTOlOtI", origin, 12500, true, false)
        assertTrue(html.contains("videoId:'h5NvTTOlOtI'"))
        assertTrue(html.contains("origin:'https://online.mobster'"))
        assertTrue(html.contains("strict-origin-when-cross-origin"))
        assertTrue(html.contains("https://www.youtube.com/iframe_api"))
        assertTrue(html.contains("controls:1"))
        assertTrue(html.contains("start:12"))
        assertFalse(html.contains("googlevideo.com"))
        assertFalse(html.contains("controls:0"))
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
