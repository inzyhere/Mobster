package com.inzyhere.universalvideoextractor

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material.icons.filled.ThumbUp
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.filled.Bookmark
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class MobsterArtworkIconTest {
    @Test fun actualMaterialVectorNamesResolve() {
        assertEquals(MbGlyph.BACK.normal, mobsterIconResource(Icons.Outlined.ArrowBack.name))
        assertEquals(MbGlyph.PLAY.normal, mobsterIconResource(Icons.Outlined.PlayArrow.name))
        assertEquals(MbGlyph.LIKE.normal, mobsterIconResource(Icons.Outlined.ThumbUp.name))
        assertEquals(MbGlyph.LIKE.selected, mobsterIconResource(Icons.Filled.ThumbUp.name))
        assertEquals(MbGlyph.SAVE.normal, mobsterIconResource(Icons.Outlined.BookmarkBorder.name))
        assertEquals(MbGlyph.SAVE.selected, mobsterIconResource(Icons.Filled.Bookmark.name))
        assertEquals(MbGlyph.BACK.normal, mobsterIconResource("AutoMirrored.Outlined.ArrowBack"))
        assertNull(mobsterIconResource("Custom.unknown"))
    }

    @Test fun sceneLayersHaveValidAnimationsAndLightDarkResources() {
        assertEquals(8, MbScene.entries.size)
        for (scene in MbScene.entries) for (layer in scene.layers) {
            assertNotNull(layer.light)
            assertNotNull(layer.dark)
            if (layer.keys.isNotEmpty()) {
                assertEquals(0f, layer.keys.first().time, 0.001f)
                assertEquals(1f, layer.keys.last().time, 0.001f)
                check(layer.duration > 0)
                check(layer.keys.zipWithNext().all { (a,b) -> a.time < b.time })
            }
        }
    }
}
