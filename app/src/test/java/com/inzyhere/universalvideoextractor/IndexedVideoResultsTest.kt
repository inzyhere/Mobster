package com.inzyhere.universalvideoextractor

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class IndexedVideoResultsTest {
    @Test fun serverVideoModesAreExclusiveAndOtherCategoriesRemainSeparate() {
        for (tab in listOf("All", "Videos", "Web")) assertTrue(IndexedVideoResults.serverVideo(tab))
        for (tab in listOf("People", "Music", "Playlists", "Live", "Shorts", "Movies", "Series"))
            assertFalse(IndexedVideoResults.serverVideo(tab))
    }

    private data class Metadata(val id: String, val date: Long?, val duration: Int)

    @Test fun sortUsesOnlyAvailableLoadedMetadataAndPreservesRelevance() {
        val rows = listOf(Metadata("unknown", null, 0), Metadata("long", 100L, 100), Metadata("short", 200L, 10))
        fun ordered(mode: IndexedVideoResults.Sort) = IndexedVideoResults.sortLoaded(rows, mode, Metadata::date, Metadata::duration).map { it.id }
        assertEquals(listOf("unknown", "long", "short"), ordered(IndexedVideoResults.Sort.RELEVANCE))
        assertEquals(listOf("short", "long", "unknown"), ordered(IndexedVideoResults.Sort.NEWEST_LOADED))
        assertEquals(listOf("short", "long", "unknown"), ordered(IndexedVideoResults.Sort.SHORTEST_LOADED))
        assertEquals(listOf("long", "short", "unknown"), ordered(IndexedVideoResults.Sort.LONGEST_LOADED))
        assertEquals(listOf(IndexedVideoResults.Sort.RELEVANCE),
            IndexedVideoResults.availableSorts(rows.take(1), Metadata::date, Metadata::duration))
    }

    @Test fun suggestionPrefixProtectsPrivateIdentifiersAndTitlesAreBounded() {
        for (prefix in listOf("a", "ab", "person@example.com", "https://example.com", "+91 7777777777", "password:secret"))
            assertFalse(IndexedVideoResults.suggestablePrefix(prefix))
        assertTrue(IndexedVideoResults.suggestablePrefix("java"))
        assertEquals(listOf("Java basics", "Java advanced"), IndexedVideoResults.suggestionTitles(
            listOf("Java basics", "JAVA BASICS", "other", "Java advanced"), "java"))
    }

    @Test fun staleSuggestionsAreRejectedAfterTabQueryGenerationOrSubmitChanges() {
        fun accept(query: String = "java", tab: String = "Videos", generation: Int = 1, submitted: Boolean = false) =
            IndexedVideoResults.acceptSuggestions("java", "Videos", 1, query, tab, generation, submitted)
        assertTrue(accept())
        assertFalse(accept(query = "javascript"))
        assertFalse(accept(tab = "Music"))
        assertFalse(accept(generation = 2))
        assertFalse(accept(submitted = true))
    }

    @Test fun publicationDatesDoNotInventMetadata() {
        assertEquals(0L, IndexedVideoResults.publicationMillis("1970-01-01T00:00:00Z"))
        assertEquals(0L, IndexedVideoResults.publicationMillis("1970-01-01"))
        assertEquals(null, IndexedVideoResults.publicationMillis("unknown"))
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
    @Test fun remoteSuggestionDependenciesIgnoreUnrelatedHistoryChanges() {
        for ((prefix,tab) in listOf("java" to "Videos", "#travel" to "Shorts", "＃travel" to "All",
            "@riya" to "Music", "riya" to "People")) {
            assertEquals(emptyList<String>(), IndexedVideoResults.localSuggestionInputs(prefix,tab,listOf("old"),listOf("title")))
            assertEquals(emptyList<String>(), IndexedVideoResults.localSuggestionInputs(prefix,tab,listOf("new"),listOf("changed")))
        }
        assertEquals(listOf("old","title"), IndexedVideoResults.localSuggestionInputs("java","Music",listOf("old"),listOf("title")))
        assertTrue(IndexedVideoResults.sameUnsubmittedPrefix("java", " java  ", false))
        assertFalse(IndexedVideoResults.sameUnsubmittedPrefix("java", " java  ", true))
        assertFalse(IndexedVideoResults.sameUnsubmittedPrefix("java", "javascript", false))
    }
}
