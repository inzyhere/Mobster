package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IndexedVideoResultsTest {
    @Test fun onlyFreshSubmissionsStartMixedSearch() {
        for (tab in listOf("All", "Videos")) {
            assertTrue(IndexedVideoResults.submitAlongside(tab, true, false, 0))
            assertFalse(IndexedVideoResults.submitAlongside(tab, true, true, 0))
            assertFalse(IndexedVideoResults.submitAlongside(tab, true, false, 1))
            assertFalse(IndexedVideoResults.submitAlongside(tab, false, false, 0))
        }
        for (tab in listOf("Web", "Music", "Playlists", "Live", "Shorts", "Movies", "Series"))
            assertFalse(IndexedVideoResults.submitAlongside(tab, true, false, 0))
    }

    private data class Item(val url: String, val sourceOnly: Boolean)

    @Test fun deferredReadIsBoundedAndCannotRepeatOrReplaceResults() {
        fun next(seconds: Int, read: Boolean = false, first: Boolean = true,
                 hits: Boolean = false, more: Boolean = false, state: String = "discovering") =
            IndexedVideoResults.deferredReadMillis(seconds, read, first, hits, more, state)
        assertEquals(10000L, next(10))
        assertEquals(95000L, next(95, state = "partial"))
        for (seconds in listOf(-1, 0, 9, 96, Int.MAX_VALUE)) assertEquals(null, next(seconds))
        assertEquals(null, next(30, read = true))
        assertEquals(null, next(30, first = false))
        assertEquals(null, next(30, hits = true))
        assertEquals(null, next(30, more = true))
        for (state in listOf("limited", "unavailable", "idle", "complete"))
            assertEquals(null, next(30, state = state))
    }

    private fun merge(a: List<Item>, b: List<Item>, blocked: Set<String> = emptySet()) =
        IndexedVideoResults.merge(a, b, blocked, Item::url) { it.substringAfterLast('/') }

    @Test fun duplicatesCannotAddDownloadPermissionOrOverrideAnExplicitBlock() {
        val first = Item("publisher/one", true)
        val second = Item("publisher/two", true)
        val other = Item("other/three", false)
        val candidates = listOf(Item("short/one", false), other, other)
        assertEquals(listOf(first, second, other), merge(listOf(first, second), candidates))
        assertEquals(listOf(second, other), merge(listOf(first, second), candidates, setOf("short/one")))
    }

    @Test fun eitherInputCanArriveFirstAndRemovedRowsDisappear() {
        val indexed = Item("publisher/one", true)
        val other = Item("other/two", false)
        assertEquals(listOf(other), merge(emptyList(), listOf(other)))
        assertEquals(listOf(indexed), merge(listOf(indexed), emptyList()))
        assertEquals(listOf(indexed, other), merge(listOf(indexed), listOf(other)))
        assertEquals(emptyList<Item>(), merge(emptyList(), emptyList()))
    }
}
