package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterLibrarySnapshotTest {
    private val safe = "https://youtu.be/abcdefghijk"
    private fun row(url: String = safe, art: String = "") = MobsterLibrarySnapshot.Row(url,"Video",art,"Creator","YouTube",1234)
    private fun safeReference(url: String) = url == safe
    private fun safeArtwork(url: String) = url.takeIf { it == "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg" }.orEmpty()
    @Test fun retainsOrderAndCursorButNeverCachesSignedArtwork() {
        val source = listOf(row(art="https://private.invalid/grant?token=secret"),row().copy(title="Second"))
        val encoded = MobsterLibrarySnapshot.encode(source,"next",9,::safeReference,::safeArtwork)!!
        assertFalse(encoded.contains("secret"))
        val page = MobsterLibrarySnapshot.decode(encoded)!!
        assertEquals(listOf("Video","Second"),page.rows.map { it.title })
        assertTrue(page.artworkIncomplete)
        assertEquals(9L,page.remoteRevision)
        assertEquals("next",page.cursor)
    }
    @Test fun rejectsMixedUnknownReferencesWithoutDroppingHistoryItems() {
        assertNull(MobsterLibrarySnapshot.encode(listOf(row(),row("https://private.invalid/watch?token=secret")),null,0,::safeReference,::safeArtwork))
        assertNull(MobsterLibrarySnapshot.encode(List(101){row()},null,0,::safeReference,::safeArtwork))
        val valid=MobsterLibrarySnapshot.decode(MobsterLibrarySnapshot.encode(listOf(row(art="https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg")),null,0,::safeReference,::safeArtwork)!!)!!
        assertFalse(valid.artworkIncomplete)
    }
}
