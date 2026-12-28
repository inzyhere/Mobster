package com.inzyhere.universalvideoextractor

import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class MobsterSearchSnapshotTest {
    private val publicPage="https://youtu.be/abcdefghijk"
    private fun row(url: String = publicPage, art: String="") = MobsterSearchSnapshot.Row("a".repeat(64),"title",url,"youtu.be",art,"creator",12,null)
    @Test fun retainsOnlyPublicMetadataWithoutDeliveryUrls() {
        val encoded=MobsterSearchSnapshot.encode(listOf(row(art="https://private.invalid/grant?token=secret"),row("https://private.invalid/watch?token=secret")),{it==publicPage},{""})!!
        assertFalse(encoded.contains("secret"))
        assertEquals(listOf(row()),MobsterSearchSnapshot.decode(encoded))
    }
    @Test fun emptyAndUnknownResultsAreNotStored() {
        assertNull(MobsterSearchSnapshot.encode(emptyList(),{true},{it}))
        assertNull(MobsterSearchSnapshot.encode(listOf(row("https://private.invalid/")),{false},{it}))
        assertEquals(60,MobsterSearchSnapshot.decode(MobsterSearchSnapshot.encode(List(61){row()},{true},{it})!!).size)
    }
}
